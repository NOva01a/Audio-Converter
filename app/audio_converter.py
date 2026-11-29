"""
Audio Converter
Converts audio files (and the soundtrack of video files) to MP3 using FFmpeg.
Portable: everything (Python, PySide6, FFmpeg, settings) lives inside the install folder.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QProgressBar, QPushButton, QRadioButton, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

APP_NAME = "Audio Converter"
APP_VERSION = "1.1.0"
APP_DIR = Path(__file__).resolve().parent          # <install>\app
ROOT = APP_DIR.parent                              # <install>
SETTINGS_FILE = ROOT / "settings.json"
ICON_FILE = APP_DIR / "icon.ico"
IS_WIN = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WIN else 0            # CREATE_NO_WINDOW: no console flashes

INPUT_EXTS = {
    # audio
    ".mp3", ".wav", ".flac", ".m4a", ".m4b", ".aac", ".ogg", ".oga", ".opus", ".wma",
    ".aiff", ".aif", ".aifc", ".alac", ".ape", ".wv", ".mka", ".ac3", ".eac3", ".dts",
    ".amr", ".au", ".caf", ".mpc", ".spx", ".tta", ".mp2", ".mpa", ".ra", ".dsf", ".w64",
    ".voc", ".gsm", ".3ga",
    # video (audio track is extracted)
    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv", ".mpg", ".mpeg",
    ".ts", ".mts", ".m2ts", ".3gp", ".vob",
}


# --------------------------------------------------------------------------- tools

def find_tool(name):
    local = ROOT / "ffmpeg" / (name + (".exe" if IS_WIN else ""))
    if local.exists():
        return str(local)
    return shutil.which(name)


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


LOSSLESS_CODECS = {"flac", "alac", "ape", "wavpack", "tta", "mlp", "truehd", "shorten", "tak", "wmalossless"}
VBR_CODECS = {"vorbis", "opus", "speex"}          # these are variable bitrate by design
CODEC_NAMES = {
    "mp3": "MP3", "mp2": "MP2", "aac": "AAC", "flac": "FLAC", "vorbis": "Vorbis", "opus": "Opus",
    "alac": "ALAC", "ape": "Monkey's Audio", "wavpack": "WavPack", "wmav1": "WMA", "wmav2": "WMA",
    "wmapro": "WMA Pro", "wmalossless": "WMA Lossless", "ac3": "Dolby AC-3", "eac3": "Dolby E-AC-3",
    "dts": "DTS", "truehd": "Dolby TrueHD", "amr_nb": "AMR-NB", "amr_wb": "AMR-WB", "tta": "TTA",
    "speex": "Speex", "musepack7": "Musepack", "musepack8": "Musepack",
}


def mp3_bitrate_mode(path):
    """Read the MP3's Xing/Info/VBRI header to tell CBR from VBR/ABR."""
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            start = 0
            if head[:3] == b"ID3" and len(head) == 10:
                size = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9]
                start = 10 + size + (10 if head[5] & 0x10 else 0)
            f.seek(start)
            data = f.read(8192)
    except OSError:
        return ""
    if b"VBRI" in data[:200]:
        return "VBR"
    for tag in (b"Info", b"Xing"):
        i = data.find(tag, 0, 200)
        if i < 0:
            continue
        if tag == b"Info":
            return "CBR"
        # Xing header: work out where the LAME tag sits, then read its VBR-method nibble
        flags = int.from_bytes(data[i + 4:i + 8], "big")
        off = i + 8 + (4 if flags & 1 else 0) + (4 if flags & 2 else 0) + \
            (100 if flags & 4 else 0) + (4 if flags & 8 else 0)
        if data[off:off + 4] in (b"LAME", b"Lavc", b"Lavf") and len(data) > off + 9:
            method = data[off + 9] & 0x0F
            if method in (1, 8):
                return "CBR"
            if method in (2, 9):
                return "ABR"
        return "VBR"
    return "CBR"   # no header at all: plain constant-bitrate file


def probe(ffprobe, path):
    """Return info about the first audio stream, any embedded cover art and tags."""
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW, timeout=120)
    data = json.loads(r.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    if r.returncode != 0 and not streams:
        msg = (r.stderr or "").strip().splitlines()
        raise RuntimeError("Not a readable audio/video file." + (f"\n{msg[-1]}" if msg else ""))
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    video = [s for s in streams if s.get("codec_type") == "video"
             and s.get("disposition", {}).get("attached_pic") != 1]
    cover = next((s["index"] for s in streams if s.get("codec_type") == "video"
                  and s.get("disposition", {}).get("attached_pic") == 1), None)
    a0 = audio[0] if audio else {}
    codec = a0.get("codec_name", "")

    bitrate = _float(a0.get("bit_rate"))
    if not bitrate and len(audio) == 1 and not video:
        bitrate = _float(fmt.get("bit_rate"))       # e.g. FLAC: only the container knows
    bits = int(_float(a0.get("bits_per_raw_sample")) or _float(a0.get("bits_per_sample")))

    if codec.startswith("pcm_"):
        mode = "Uncompressed"
    elif codec in LOSSLESS_CODECS:
        mode = "Lossless"
    elif codec == "mp3":
        mode = mp3_bitrate_mode(path)
    elif codec in VBR_CODECS:
        mode = "VBR"
    else:
        mode = ""
    if bits and mode in ("Uncompressed", "Lossless"):
        mode += f" {bits}-bit"

    name = "PCM" if codec.startswith("pcm_") else CODEC_NAMES.get(codec, codec.upper())
    if codec == "aac" and a0.get("profile") and a0["profile"] not in ("LC", "unknown"):
        name += f" ({a0['profile']})"

    return {
        "has_audio": bool(audio),
        "has_video": bool(video),
        "audio_tracks": len(audio),
        "duration": _float(fmt.get("duration")) or _float(a0.get("duration")),
        "channels": int(a0.get("channels") or 0),
        "layout": a0.get("channel_layout", ""),
        "sample_rate": int(_float(a0.get("sample_rate"))),
        "bitrate": bitrate,
        "codec": name,
        "mode": mode,
        "cover_index": cover,
        "global_tags": bool(fmt.get("tags")),
        "stream_tags": bool(a0.get("tags")),
    }


def fmt_duration(sec):
    if not sec:
        return "?"
    sec = int(round(sec))
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_channels(n, layout):
    if not n:
        return "?"
    named = {1: "Mono", 2: "Stereo", 6: "5.1", 8: "7.1"}
    return named.get(n) or (layout.split("(")[0] if layout else f"{n} ch")


def fmt_rate(hz):
    if not hz:
        return "?"
    return f"{hz / 1000:g} kHz"


def fmt_bitrate(bps, mode):
    if not bps:
        return "?"
    k = round(bps / 1000)
    return f"~{k} kbps" if mode in ("VBR", "ABR") else f"{k} kbps"


# ----------------------------------------------------------------- output formats
# Add new formats here later (e.g. FLAC, WAV, OGG); the UI picks them up automatically.

def mp3_codec_args(opts):
    args = ["-c:a", "libmp3lame"]
    if opts["mp3_mode"] == "cbr":
        args += ["-b:a", f"{opts['mp3_bitrate']}k"]
    else:
        args += ["-q:a", str(opts["mp3_vbr"])]
    return args + ["-id3v2_version", "3", "-write_id3v1", "1"]


FORMATS = {
    "MP3": {"ext": ".mp3", "muxer": "mp3", "codec_args": mp3_codec_args, "cover_art": True},
}


# --------------------------------------------------------------------- conversion

class TaskSignals(QObject):
    started = Signal(int)
    progress = Signal(int, int)        # job id, percent
    done = Signal(int, str, str)       # job id, state, message


class ProbeSignals(QObject):
    done = Signal(int, object)         # job id, info dict (or {"error": ...})


class ProbeTask(QRunnable):
    def __init__(self, job_id, src, ffprobe):
        super().__init__()
        self.job_id, self.src, self.ffprobe = job_id, src, ffprobe
        self.signals = ProbeSignals()

    def run(self):
        try:
            info = probe(self.ffprobe, self.src)
        except Exception as e:  # noqa: BLE001
            info = {"error": str(e)}
        self.signals.done.emit(self.job_id, info)


class ConvertTask(QRunnable):
    def __init__(self, job_id, src, dst, opts, ffmpeg, ffprobe, info=None):
        super().__init__()
        self.job_id, self.src, self.dst, self.opts = job_id, Path(src), Path(dst), opts
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.info = info if info and "error" not in info else None
        self.signals = TaskSignals()
        self.proc = None
        self.cancelled = False

    def cancel(self):
        self.cancelled = True
        p = self.proc
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def run(self):
        if self.cancelled:
            self.signals.done.emit(self.job_id, "Cancelled", "")
            return
        self.signals.started.emit(self.job_id)
        tmp = self.dst.with_name(self.dst.name + ".part")
        try:
            info = self.info or probe(self.ffprobe, self.src)
            if not info["has_audio"]:
                self.signals.done.emit(self.job_id, "Failed", "No audio track found in this file.")
                return
            self.dst.parent.mkdir(parents=True, exist_ok=True)
            fmt = FORMATS[self.opts["format"]]
            want_cover = (self.opts["keep_cover"] and fmt["cover_art"]
                          and info["cover_index"] is not None)
            ok, err = self._run_ffmpeg(info, tmp, fmt, want_cover)
            if not ok and want_cover and not self.cancelled:
                ok, err = self._run_ffmpeg(info, tmp, fmt, False)   # retry without cover art
            if self.cancelled:
                self.signals.done.emit(self.job_id, "Cancelled", "")
            elif ok:
                os.replace(tmp, self.dst)
                self.signals.done.emit(self.job_id, "Done", str(self.dst))
            else:
                self.signals.done.emit(self.job_id, "Failed", err or "FFmpeg failed.")
        except Exception as e:  # noqa: BLE001
            self.signals.done.emit(self.job_id, "Failed", str(e))
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def _run_ffmpeg(self, info, tmp, fmt, cover):
        o = self.opts
        cmd = [self.ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
               "-progress", "pipe:1", "-nostats", "-i", str(self.src), "-map", "0:a:0"]
        if cover:
            cmd += ["-map", f"0:{info['cover_index']}", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
        cmd += fmt["codec_args"](o)
        if o["sample_rate"] != "keep":
            cmd += ["-ar", str(o["sample_rate"])]
        if o["channels"] == "mono":
            cmd += ["-ac", "1"]
        elif o["channels"] == "stereo" or info["channels"] > 2:
            cmd += ["-ac", "2"]                      # MP3 can only hold mono/stereo
        if o["keep_meta"]:
            # Ogg/Opus keep their tags on the stream rather than the container
            src_meta = "0:s:a:0" if (not info["global_tags"] and info["stream_tags"]) else "0"
            cmd += ["-map_metadata", src_meta]
        else:
            cmd += ["-map_metadata", "-1", "-map_chapters", "-1"]
        cmd += ["-f", fmt["muxer"], str(tmp)]

        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", errors="replace",
                                     creationflags=NO_WINDOW)
        err_lines = []
        t = threading.Thread(target=lambda: err_lines.extend(self.proc.stderr), daemon=True)
        t.start()
        dur = info["duration"]
        last = -1
        for line in self.proc.stdout:
            key, _, val = line.strip().partition("=")
            if key in ("out_time_us", "out_time_ms") and dur > 0:
                pct = int(min(99, max(0, _float(val) / 1e6 / dur * 100)))
                if pct != last:
                    last = pct
                    self.signals.progress.emit(self.job_id, pct)
        self.proc.wait()
        t.join(timeout=2)
        err = " ".join(l.strip() for l in err_lines if l.strip())[-400:]
        return self.proc.returncode == 0, err


# ---------------------------------------------------------------------- shortcuts

def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def create_shortcut(lnk_path):
    target = ROOT / "python" / "pythonw.exe"
    ps = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(lnk_path)});"
        f"$s.TargetPath={_ps_quote(target)};"
        f"$s.Arguments={_ps_quote(chr(34) + str(APP_DIR / 'audio_converter.py') + chr(34))};"
        f"$s.WorkingDirectory={_ps_quote(ROOT)};"
        f"$s.IconLocation={_ps_quote(str(ICON_FILE) + ',0')};"
        f"$s.Description='Convert audio files to MP3';$s.Save()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-Command", ps], capture_output=True, text=True, creationflags=NO_WINDOW)
    return r.returncode == 0, r.stderr.strip()


def repair_folder_shortcut():
    """After the folder was copied/moved, point the in-folder shortcut at the new location."""
    if not IS_WIN or not (ROOT / "python" / "pythonw.exe").exists():
        return
    lnk = ROOT / f"{APP_NAME}.lnk"
    expected = str(ROOT / "python" / "pythonw.exe").lower()
    if lnk.exists():
        ps = f"(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(lnk)}).TargetPath"
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.stdout.strip().lower() == expected:
            return
    create_shortcut(lnk)


def desktop_dir():
    if IS_WIN:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "[Environment]::GetFolderPath('Desktop')"],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.stdout.strip():
            return Path(r.stdout.strip())
    return Path.home() / "Desktop"


# --------------------------------------------------------------------------- theme

def apply_dark_theme(app):
    app.setStyle("Fusion")
    p = QPalette()
    bg, base, alt, text = QColor(30, 31, 34), QColor(22, 23, 26), QColor(38, 40, 44), QColor(225, 227, 230)
    accent = QColor(64, 156, 255)
    for role, col in [
        (QPalette.Window, bg), (QPalette.WindowText, text), (QPalette.Base, base),
        (QPalette.AlternateBase, alt), (QPalette.ToolTipBase, alt), (QPalette.ToolTipText, text),
        (QPalette.Text, text), (QPalette.Button, alt), (QPalette.ButtonText, text),
        (QPalette.Highlight, accent), (QPalette.HighlightedText, QColor(255, 255, 255)),
        (QPalette.Link, accent), (QPalette.PlaceholderText, QColor(120, 124, 130)),
    ]:
        p.setColor(role, col)
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(110, 113, 118))
    app.setPalette(p)
    app.setStyleSheet("""
        QWidget { font-size: 10pt; }
        QGroupBox { border: 1px solid #3a3d42; border-radius: 6px; margin-top: 14px; padding: 8px; }
        QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #9aa0a8; }
        QPushButton { background: #2c2f34; border: 1px solid #41454b; border-radius: 5px; padding: 6px 14px; }
        QPushButton:hover { background: #353940; border-color: #4f555d; }
        QPushButton:pressed { background: #25282c; }
        QPushButton:disabled { color: #6e7176; border-color: #33363a; }
        QPushButton#primary { background: #2f74d0; border-color: #3b84e6; color: white; font-weight: 600; }
        QPushButton#primary:hover { background: #3b84e6; }
        QPushButton#primary:disabled { background: #2a3a50; color: #8090a5; border-color: #2a3a50; }
        QLineEdit, QComboBox, QSpinBox { background: #16171a; border: 1px solid #3a3d42; border-radius: 4px; padding: 4px 6px; }
        QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #409cff; }
        QComboBox QAbstractItemView { background: #1e1f22; border: 1px solid #3a3d42; selection-background-color: #2f74d0; }
        QTableWidget { background: #16171a; border: 1px solid #3a3d42; border-radius: 6px; gridline-color: #2a2c30; }
        QHeaderView::section { background: #26282c; color: #9aa0a8; border: none; border-right: 1px solid #33363a; padding: 5px; }
        QProgressBar { background: #24262a; border: 1px solid #33363a; border-radius: 4px; text-align: center; color: #e1e3e6; }
        QProgressBar::chunk { background: #2f74d0; border-radius: 3px; }
        QProgressBar[state="Done"]::chunk { background: #2e9d5b; }
        QProgressBar[state="Failed"]::chunk { background: #c0453a; }
        QProgressBar[state="Skipped"]::chunk, QProgressBar[state="Cancelled"]::chunk { background: #6b6f75; }
        QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px;
            border: 1px solid #5a5f66; background: #16171a; }
        QRadioButton::indicator:checked { border-color: #409cff; background: qradialgradient(
            cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #409cff, stop:0.5 #409cff,
            stop:0.6 #16171a, stop:1 #16171a); }
        QLabel#hint { color: #7d828a; font-size: 13pt; border: 2px dashed #3a3d42; border-radius: 10px; }
        QScrollBar:vertical { background: #1b1c1f; width: 12px; }
        QScrollBar::handle:vertical { background: #3a3d42; border-radius: 5px; min-height: 30px; }
        QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
    """)


# ----------------------------------------------------------------------- main UI

class Job:
    _next = 1

    def __init__(self, src, base=None):
        self.id = Job._next
        Job._next += 1
        self.src = Path(src)
        self.base = Path(base) if base else None
        self.state = "Waiting"
        self.message = ""
        self.dst = None
        self.info = None


DEFAULTS = {
    "format": "MP3", "mp3_mode": "cbr", "mp3_bitrate": 320, "mp3_vbr": 0,
    "sample_rate": "keep", "channels": "keep", "keep_meta": True, "keep_cover": True,
    "out_mode": "same", "out_dir": "", "keep_structure": True, "conflict": "rename",
    "workers": max(1, min(4, (os.cpu_count() or 2) // 2)), "last_dir": "",
    "hidden_columns": [],
}

COLUMNS = ["File", "Type", "Codec", "Duration", "Bitrate", "Sample rate", "Channels", "Mode",
           "Size", "Folder", "Status"]
(COL_FILE, COL_TYPE, COL_CODEC, COL_DURATION, COL_BITRATE, COL_RATE, COL_CHANNELS, COL_MODE,
 COL_SIZE, COL_FOLDER, COL_STATUS) = range(len(COLUMNS))
INFO_COLS = (COL_CODEC, COL_DURATION, COL_BITRATE, COL_RATE, COL_CHANNELS, COL_MODE)


# --------------------------------------------------------------------------- updates

UPDATE_REPO = "NOva01a/Audio-Converter"            # fixed: updates only ever come from here


def update_config():
    import app_updater
    return app_updater.UpdateConfig(app_id="audio-converter", app_name=APP_NAME, repo=UPDATE_REPO, root=ROOT,
                                    launch=["{root}/python/pythonw.exe", "{root}/app/audio_converter.py"])


class UpdatePrefs:
    """The updater's settings, kept in settings.json with the app's other settings."""

    def __init__(self, win):
        self.win = win

    def get(self, key, default=None):
        v = self.win.settings.get(key)
        return default if v in (None, "") else v

    def set(self, key, value):
        self.win.settings[key] = value
        try:
            SETTINGS_FILE.write_text(json.dumps(self.win.settings, indent=2), encoding="utf-8")
        except OSError:
            pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        if ICON_FILE.exists():
            self.setWindowIcon(QIcon(str(ICON_FILE)))
        self.resize(1280, 760)
        self.setAcceptDrops(True)

        self.settings = dict(DEFAULTS)
        self._load_settings()
        self.jobs = []
        self.tasks = {}
        self.active = set()
        self.batch_total = 0
        self.batch_done = 0
        self.pool = QThreadPool(self)
        self.probe_pool = QThreadPool(self)
        self.probe_pool.setMaxThreadCount(4)
        self.probes = {}
        self.ffmpeg = find_tool("ffmpeg")
        self.ffprobe = find_tool("ffprobe")

        self._build_ui()
        self._apply_settings_to_ui()
        self._refresh()

        if not (self.ffmpeg and self.ffprobe):
            QTimer.singleShot(200, lambda: QMessageBox.critical(
                self, APP_NAME, "FFmpeg was not found.\n\nExpected it in:\n"
                f"{ROOT / 'ffmpeg'}\n\nRun Setup again to download it."))
        threading.Thread(target=repair_folder_shortcut, daemon=True).start()

    # ---------- UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # toolbar
        bar = QHBoxLayout()
        self.btn_add = QPushButton("Add files…")
        self.btn_add_dir = QPushButton("Add folder…")
        self.btn_remove = QPushButton("Remove selected")
        self.btn_clear_done = QPushButton("Clear finished")
        self.btn_clear = QPushButton("Clear all")
        self.btn_shortcut = QPushButton("Create desktop shortcut")
        self.btn_shortcut.setEnabled(IS_WIN)
        self.btn_updates = QPushButton("Updates…")
        self.btn_updates.setToolTip("Update Audio Converter from its GitHub page, or go back to the previous version")
        self.btn_updates.clicked.connect(self.show_updates)
        for b in (self.btn_add, self.btn_add_dir, self.btn_remove, self.btn_clear_done, self.btn_clear):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(self.btn_shortcut)
        bar.addWidget(self.btn_updates)
        root.addLayout(bar)

        # file list / drop hint
        self.stack = QStackedWidget()
        hint = QLabel("Drag audio or video files / folders here\n\nor use “Add files…”")
        hint.setObjectName("hint")
        hint.setAlignment(Qt.AlignCenter)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        h = self.table.horizontalHeader()
        h.setMinimumSectionSize(50)
        for c in range(len(COLUMNS)):
            h.setSectionResizeMode(c, QHeaderView.Interactive)
        widths = {COL_FILE: 260, COL_TYPE: 90, COL_CODEC: 90, COL_DURATION: 70, COL_BITRATE: 90,
                  COL_RATE: 85, COL_CHANNELS: 70, COL_MODE: 150, COL_SIZE: 75, COL_STATUS: 150}
        for c, wd in widths.items():
            self.table.setColumnWidth(c, wd)
        h.setSectionResizeMode(COL_FOLDER, QHeaderView.Stretch)
        h.setSectionResizeMode(COL_STATUS, QHeaderView.Fixed)
        h.setContextMenuPolicy(Qt.CustomContextMenu)
        h.customContextMenuRequested.connect(self._header_menu)
        h.setToolTip("Right-click to show or hide columns")
        for c in self.settings.get("hidden_columns", []):
            if 0 < c < len(COLUMNS) and c != COL_STATUS:
                self.table.setColumnHidden(c, True)
        self.stack.addWidget(hint)
        self.stack.addWidget(self.table)
        root.addWidget(self.stack, 1)

        # settings
        row = QHBoxLayout()
        g_fmt = QGroupBox("Output format")
        f1 = QFormLayout(g_fmt)
        self.cb_format = QComboBox()
        self.cb_format.addItems(list(FORMATS))
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("Constant bitrate (CBR)", "cbr")
        self.cb_mode.addItem("Variable bitrate (VBR)", "vbr")
        self.cb_bitrate = QComboBox()
        for b in (320, 256, 224, 192, 160, 128, 96, 64):
            self.cb_bitrate.addItem(f"{b} kbps", b)
        self.cb_vbr = QComboBox()
        vbr_labels = ["V0 – best (~245 kbps)", "V1 (~225 kbps)", "V2 (~190 kbps)", "V3 (~175 kbps)",
                      "V4 (~165 kbps)", "V5 (~130 kbps)", "V6 (~115 kbps)", "V7 (~100 kbps)",
                      "V8 (~85 kbps)", "V9 – smallest (~65 kbps)"]
        for i, t in enumerate(vbr_labels):
            self.cb_vbr.addItem(t, i)
        self.cb_rate = QComboBox()
        for label, v in (("Keep original", "keep"), ("48000 Hz", 48000), ("44100 Hz", 44100),
                         ("32000 Hz", 32000), ("22050 Hz", 22050)):
            self.cb_rate.addItem(label, v)
        self.cb_channels = QComboBox()
        for label, v in (("Keep original", "keep"), ("Stereo", "stereo"), ("Mono", "mono")):
            self.cb_channels.addItem(label, v)
        self.lbl_quality = QLabel("Bitrate:")
        f1.addRow("Format:", self.cb_format)
        f1.addRow("Mode:", self.cb_mode)
        q = QHBoxLayout()
        q.addWidget(self.cb_bitrate)
        q.addWidget(self.cb_vbr)
        f1.addRow(self.lbl_quality, q)
        f1.addRow("Sample rate:", self.cb_rate)
        f1.addRow("Channels:", self.cb_channels)
        self.chk_meta = QCheckBox("Keep tags (title, artist, album…)")
        self.chk_cover = QCheckBox("Keep cover art")
        f1.addRow(self.chk_meta)
        f1.addRow(self.chk_cover)
        row.addWidget(g_fmt, 1)

        g_out = QGroupBox("Output location")
        v2 = QVBoxLayout(g_out)
        self.rb_same = QRadioButton("Same folder as the original file")
        self.rb_custom = QRadioButton("This folder:")
        self.out_group = QButtonGroup(self)
        self.out_group.addButton(self.rb_same)
        self.out_group.addButton(self.rb_custom)
        v2.addWidget(self.rb_same)
        hr = QHBoxLayout()
        hr.addWidget(self.rb_custom)
        self.ed_out = QLineEdit()
        self.ed_out.setPlaceholderText("Choose an output folder")
        self.btn_browse = QPushButton("Browse…")
        hr.addWidget(self.ed_out, 1)
        hr.addWidget(self.btn_browse)
        v2.addLayout(hr)
        self.chk_struct = QCheckBox("Keep subfolder structure for added folders")
        v2.addWidget(self.chk_struct)
        f2 = QFormLayout()
        self.cb_conflict = QComboBox()
        self.cb_conflict.addItem("Add a number (song (1).mp3)", "rename")
        self.cb_conflict.addItem("Overwrite", "overwrite")
        self.cb_conflict.addItem("Skip", "skip")
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, max(2, os.cpu_count() or 2))
        f2.addRow("If the file already exists:", self.cb_conflict)
        f2.addRow("Files at the same time:", self.sp_workers)
        v2.addLayout(f2)
        v2.addStretch()
        row.addWidget(g_out, 1)
        root.addLayout(row)

        # bottom
        bottom = QHBoxLayout()
        self.lbl_status = QLabel()
        self.overall = QProgressBar()
        self.overall.setMaximumWidth(320)
        self.overall.setVisible(False)
        self.btn_open = QPushButton("Open output folder")
        self.btn_cancel = QPushButton("Cancel")
        self.btn_convert = QPushButton("Convert")
        self.btn_convert.setObjectName("primary")
        self.btn_convert.setMinimumWidth(140)
        bottom.addWidget(self.lbl_status, 1)
        bottom.addWidget(self.overall)
        bottom.addWidget(self.btn_open)
        bottom.addWidget(self.btn_cancel)
        bottom.addWidget(self.btn_convert)
        root.addLayout(bottom)

        # signals
        self.btn_add.clicked.connect(self.add_files_dialog)
        self.btn_add_dir.clicked.connect(self.add_folder_dialog)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear.clicked.connect(self.clear_all)
        self.btn_clear_done.clicked.connect(self.clear_finished)
        self.btn_shortcut.clicked.connect(self.make_desktop_shortcut)
        self.btn_browse.clicked.connect(self.browse_output)
        self.btn_convert.clicked.connect(self.start)
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_open.clicked.connect(self.open_output)
        self.cb_mode.currentIndexChanged.connect(self._mode_changed)
        self.rb_same.toggled.connect(self._out_changed)
        self.table.itemSelectionChanged.connect(self._refresh)

    def _mode_changed(self):
        vbr = self.cb_mode.currentData() == "vbr"
        self.cb_bitrate.setVisible(not vbr)
        self.cb_vbr.setVisible(vbr)
        self.lbl_quality.setText("Quality:" if vbr else "Bitrate:")

    def _out_changed(self):
        custom = self.rb_custom.isChecked()
        self.ed_out.setEnabled(custom)
        self.btn_browse.setEnabled(custom)
        self.chk_struct.setEnabled(custom)

    # ---------- settings
    def _load_settings(self):
        try:
            self.settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        if self.settings.get("format") not in FORMATS:
            self.settings["format"] = "MP3"

    def _save_settings(self):
        self._read_ui_settings()
        try:
            SETTINGS_FILE.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _select(combo, value):
        i = combo.findData(value)
        if i >= 0:
            combo.setCurrentIndex(i)

    def _apply_settings_to_ui(self):
        s = self.settings
        self.cb_format.setCurrentText(s["format"])
        self._select(self.cb_mode, s["mp3_mode"])
        self._select(self.cb_bitrate, s["mp3_bitrate"])
        self._select(self.cb_vbr, s["mp3_vbr"])
        self._select(self.cb_rate, s["sample_rate"])
        self._select(self.cb_channels, s["channels"])
        self._select(self.cb_conflict, s["conflict"])
        self.chk_meta.setChecked(s["keep_meta"])
        self.chk_cover.setChecked(s["keep_cover"])
        (self.rb_custom if s["out_mode"] == "custom" else self.rb_same).setChecked(True)
        self.ed_out.setText(s["out_dir"])
        self.chk_struct.setChecked(s["keep_structure"])
        self.sp_workers.setValue(int(s["workers"]))
        self._mode_changed()
        self._out_changed()

    def _read_ui_settings(self):
        s = self.settings
        s["format"] = self.cb_format.currentText()
        s["mp3_mode"] = self.cb_mode.currentData()
        s["mp3_bitrate"] = self.cb_bitrate.currentData()
        s["mp3_vbr"] = self.cb_vbr.currentData()
        s["sample_rate"] = self.cb_rate.currentData()
        s["channels"] = self.cb_channels.currentData()
        s["keep_meta"] = self.chk_meta.isChecked()
        s["keep_cover"] = self.chk_cover.isChecked()
        s["out_mode"] = "custom" if self.rb_custom.isChecked() else "same"
        s["out_dir"] = self.ed_out.text().strip()
        s["keep_structure"] = self.chk_struct.isChecked()
        s["conflict"] = self.cb_conflict.currentData()
        s["workers"] = self.sp_workers.value()
        return s

    # ---------- adding files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.add_paths(paths)

    def add_files_dialog(self):
        pattern = " ".join(f"*{x}" for x in sorted(INPUT_EXTS))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add files", self.settings.get("last_dir", ""),
            f"Audio and video files ({pattern});;All files (*.*)")
        if files:
            self.settings["last_dir"] = str(Path(files[0]).parent)
            self.add_paths(files, from_dialog=True)

    def add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder", self.settings.get("last_dir", ""))
        if d:
            self.settings["last_dir"] = d
            self.add_paths([d])

    def add_paths(self, paths, from_dialog=False):
        known = {str(j.src).lower() for j in self.jobs}
        added = 0
        for p in map(Path, paths):
            if p.is_dir():
                items = [(f, p) for f in sorted(p.rglob("*"))
                         if f.is_file() and f.suffix.lower() in INPUT_EXTS]
            elif p.is_file() and (from_dialog or p.suffix.lower() in INPUT_EXTS):
                items = [(p, None)]
            else:
                items = []
            for f, base in items:
                if str(f).lower() in known:
                    continue
                known.add(str(f).lower())
                self._add_job(Job(f, base))
                added += 1
        self._refresh()
        if added == 0 and paths:
            self.lbl_status.setText("No new audio/video files found.")

    def _add_job(self, job):
        self.jobs.append(job)
        r = self.table.rowCount()
        self.table.insertRow(r)
        it = QTableWidgetItem(job.src.name)
        it.setData(Qt.UserRole, job.id)
        it.setToolTip(str(job.src))
        self.table.setItem(r, COL_FILE, it)
        folder = QTableWidgetItem(str(job.src.parent))
        folder.setToolTip(str(job.src.parent))
        self.table.setItem(r, COL_FOLDER, folder)
        self.table.setItem(r, COL_TYPE, QTableWidgetItem(job.src.suffix.lstrip(".").upper()))
        try:
            size = human_size(job.src.stat().st_size)
        except OSError:
            size = "?"
        si = QTableWidgetItem(size)
        si.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setItem(r, COL_SIZE, si)
        for c in INFO_COLS:
            it = QTableWidgetItem("…")
            it.setForeground(QColor(110, 113, 118))
            self.table.setItem(r, c, it)
        bar = QProgressBar()
        bar.setRange(0, 100)
        self.table.setCellWidget(r, COL_STATUS, bar)
        self._set_state(job, "Waiting")
        if self.ffprobe:
            task = ProbeTask(job.id, job.src, self.ffprobe)
            task.setAutoDelete(False)
            task.signals.done.connect(self._on_probed)
            self.probes[job.id] = task
            self.probe_pool.start(task)

    def _on_probed(self, jid, info):
        self.probes.pop(jid, None)
        job = self._job(jid)
        r = self._row_of(jid)
        if not job or r < 0:
            return
        grey, red = QColor(110, 113, 118), QColor(225, 110, 100)

        def put(col, text, tip=None, color=None, right=False):
            it = self.table.item(r, col)
            it.setText(text)
            it.setForeground(color or self.palette().color(QPalette.Text))
            if tip:
                it.setToolTip(tip)
            if right:
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

        if "error" in info:
            put(COL_CODEC, "Unreadable", info["error"], red)
            for c in INFO_COLS[1:]:
                put(c, "", color=grey)
            return
        job.info = info
        if not info["has_audio"]:
            put(COL_CODEC, "No audio", "This file has no audio track to convert.", red)
            for c in INFO_COLS[1:]:
                put(c, "", color=grey)
        else:
            tracks = info["audio_tracks"]
            put(COL_CODEC, info["codec"],
                f"{tracks} audio tracks – the first one is converted" if tracks > 1 else None)
            put(COL_DURATION, fmt_duration(info["duration"]), right=True)
            put(COL_BITRATE, fmt_bitrate(info["bitrate"], info["mode"]),
                "Average bitrate" if info["mode"] in ("VBR", "ABR") else None, right=True)
            put(COL_RATE, fmt_rate(info["sample_rate"]), right=True)
            put(COL_CHANNELS, fmt_channels(info["channels"], info["layout"]))
            put(COL_MODE, info["mode"] or "–", None, None if info["mode"] else grey)
        if info["has_video"]:
            put(COL_TYPE, self.table.item(r, COL_TYPE).text() + " · video",
                "Video file – only the audio is converted")

    def _header_menu(self, pos):
        menu = QMenu(self)
        for c, name in enumerate(COLUMNS):
            if c in (COL_FILE, COL_STATUS):
                continue
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(not self.table.isColumnHidden(c))
            act.toggled.connect(lambda on, c=c: self._toggle_column(c, on))
        menu.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def _toggle_column(self, col, visible):
        self.table.setColumnHidden(col, not visible)
        self.settings["hidden_columns"] = [c for c in range(len(COLUMNS)) if self.table.isColumnHidden(c)]

    # ---------- list management
    def _row_of(self, job_id):
        for r in range(self.table.rowCount()):
            if self.table.item(r, COL_FILE).data(Qt.UserRole) == job_id:
                return r
        return -1

    def _job(self, job_id):
        return next((j for j in self.jobs if j.id == job_id), None)

    def _set_state(self, job, state, msg="", pct=None):
        job.state, job.message = state, msg
        r = self._row_of(job.id)
        if r < 0:
            return
        bar = self.table.cellWidget(r, COL_STATUS)
        if pct is None:
            pct = 100 if state in ("Done", "Failed", "Skipped", "Cancelled") else 0
        bar.setValue(pct)
        bar.setFormat(f"{pct}%" if state == "Converting" else state)
        bar.setProperty("state", state)
        bar.style().unpolish(bar)
        bar.style().polish(bar)
        tip = msg if msg else state
        bar.setToolTip(tip)
        self.table.item(r, COL_FILE).setToolTip(f"{job.src}\n{tip}")

    def _remove_rows(self, ids):
        for r in reversed(range(self.table.rowCount())):
            if self.table.item(r, COL_FILE).data(Qt.UserRole) in ids:
                self.table.removeRow(r)
        self.jobs = [j for j in self.jobs if j.id not in ids]
        self._refresh()

    def remove_selected(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        ids = {self.table.item(r, COL_FILE).data(Qt.UserRole) for r in rows}
        ids = {i for i in ids if self._job(i).state not in ("Queued", "Converting")}
        self._remove_rows(ids)

    def clear_finished(self):
        self._remove_rows({j.id for j in self.jobs if j.state in ("Done", "Skipped")})

    def clear_all(self):
        if self.active:
            return
        self._remove_rows({j.id for j in self.jobs})

    def _refresh(self):
        busy = bool(self.active)
        self.stack.setCurrentIndex(1 if self.jobs else 0)
        pending = [j for j in self.jobs if j.state in ("Waiting", "Failed", "Cancelled")]
        self.btn_convert.setEnabled(not busy and bool(pending))
        self.btn_convert.setText(f"Convert {len(pending)} file{'s' if len(pending) != 1 else ''}"
                                 if pending else "Convert")
        self.btn_cancel.setEnabled(busy)
        self.btn_clear.setEnabled(not busy and bool(self.jobs))
        self.btn_remove.setEnabled(bool(self.table.selectedIndexes()))
        self.btn_clear_done.setEnabled(any(j.state in ("Done", "Skipped") for j in self.jobs))
        for w in (self.cb_format, self.cb_mode, self.cb_bitrate, self.cb_vbr, self.cb_rate,
                  self.cb_channels, self.chk_meta, self.chk_cover, self.rb_same, self.rb_custom,
                  self.cb_conflict, self.sp_workers):
            w.setEnabled(not busy)
        if not busy:
            self._out_changed()
        else:
            for w in (self.ed_out, self.btn_browse, self.chk_struct):
                w.setEnabled(False)
        if busy:
            self.lbl_status.setText(f"Converting… {self.batch_done} of {self.batch_total} finished")
        elif self.jobs:
            counts = {}
            for j in self.jobs:
                counts[j.state] = counts.get(j.state, 0) + 1
            order = ("Waiting", "Done", "Failed", "Skipped", "Cancelled")
            self.lbl_status.setText(f"{len(self.jobs)} file(s) — " + ", ".join(
                f"{counts[k]} {k.lower()}" for k in order if k in counts))
        else:
            self.lbl_status.setText("")

    # ---------- output
    def browse_output(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.ed_out.text())
        if d:
            self.ed_out.setText(d)

    def open_output(self):
        s = self._read_ui_settings()
        target = None
        if s["out_mode"] == "custom" and s["out_dir"]:
            target = Path(s["out_dir"])
        else:
            done = [j for j in self.jobs if j.state == "Done" and j.dst]
            if done:
                target = done[-1].dst.parent
            elif self.jobs:
                target = self.jobs[0].src.parent
        if target and target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _output_path(self, job, s, reserved):
        ext = FORMATS[s["format"]]["ext"]
        if s["out_mode"] == "custom":
            out_dir = Path(s["out_dir"])
            if s["keep_structure"] and job.base:
                out_dir = out_dir / job.base.name / job.src.parent.relative_to(job.base)
        else:
            out_dir = job.src.parent
        dst = out_dir / (job.src.stem + ext)
        same_as_src = str(dst.resolve()).lower() == str(job.src.resolve()).lower()
        taken = lambda p: p.exists() or str(p).lower() in reserved  # noqa: E731
        if taken(dst) or same_as_src:
            mode = "rename" if same_as_src else s["conflict"]
            if mode == "skip" and dst.exists():
                return None
            if mode == "rename" or str(dst).lower() in reserved:
                n = 1
                while True:
                    cand = out_dir / f"{job.src.stem} ({n}){ext}"
                    if not taken(cand) and cand != job.src:
                        dst = cand
                        break
                    n += 1
        reserved.add(str(dst).lower())
        return dst

    # ---------- conversion
    def start(self):
        if not (self.ffmpeg and self.ffprobe):
            QMessageBox.critical(self, APP_NAME, "FFmpeg is missing. Run Setup again.")
            return
        s = dict(self._read_ui_settings())
        if s["out_mode"] == "custom":
            if not s["out_dir"]:
                QMessageBox.warning(self, APP_NAME, "Choose an output folder first.")
                return
            try:
                Path(s["out_dir"]).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.critical(self, APP_NAME, f"Can't use the output folder:\n{e}")
                return
        self._save_settings()
        pending = [j for j in self.jobs if j.state in ("Waiting", "Failed", "Cancelled")]
        self.pool.setMaxThreadCount(s["workers"])
        reserved = set()
        self.batch_total, self.batch_done = 0, 0
        for job in pending:
            if not job.src.exists():
                self._set_state(job, "Failed", "The original file no longer exists.")
                continue
            dst = self._output_path(job, s, reserved)
            if dst is None:
                self._set_state(job, "Skipped", "Output file already exists.")
                continue
            job.dst = dst
            task = ConvertTask(job.id, job.src, dst, s, self.ffmpeg, self.ffprobe, job.info)
            task.setAutoDelete(False)
            task.signals.started.connect(self._on_started)
            task.signals.progress.connect(self._on_progress)
            task.signals.done.connect(self._on_done)
            self.tasks[job.id] = task
            self.active.add(job.id)
            self._set_state(job, "Queued")
            self.batch_total += 1
        if self.batch_total:
            self.overall.setRange(0, self.batch_total)
            self.overall.setValue(0)
            self.overall.setVisible(True)
            for jid in list(self.active):
                self.pool.start(self.tasks[jid])
        self._refresh()

    def _on_started(self, jid):
        job = self._job(jid)
        if job and jid in self.active:
            self._set_state(job, "Converting", pct=0)

    def _on_progress(self, jid, pct):
        job = self._job(jid)
        if job and job.state == "Converting":
            self._set_state(job, "Converting", pct=pct)

    def _on_done(self, jid, state, msg):
        if jid not in self.active:
            return
        job = self._job(jid)
        if job:
            self._set_state(job, state, msg)
        self._finish_one(jid)

    def _finish_one(self, jid):
        self.active.discard(jid)
        self.tasks.pop(jid, None)
        self.batch_done += 1
        self.overall.setValue(self.batch_done)
        if not self.active:
            self.overall.setVisible(False)
        self._refresh()

    def cancel(self):
        for t in self.tasks.values():
            t.cancel()
        self.pool.clear()   # drop the ones that haven't started yet
        for jid in list(self.active):
            job = self._job(jid)
            if job and job.state == "Queued":
                self._set_state(job, "Cancelled")
                self._finish_one(jid)

    # ---------- misc
    def make_desktop_shortcut(self):
        lnk = desktop_dir() / f"{APP_NAME}.lnk"
        ok, err = create_shortcut(lnk)
        if ok:
            QMessageBox.information(self, APP_NAME, f"Desktop shortcut created:\n{lnk}")
        else:
            QMessageBox.warning(self, APP_NAME, f"Couldn't create the shortcut.\n\n{err}")

    # ---------- updates
    def show_updates(self):
        from update_dialog import open_updates
        open_updates(update_config(), UpdatePrefs(self), self, self.close)

    def update_startup(self):
        try:
            from update_dialog import on_startup
            on_startup(update_config(), UpdatePrefs(self), self, self.close)
        except Exception:  # noqa: BLE001 - never block start-up on updates
            pass

    def closeEvent(self, e):
        self.probe_pool.clear()
        if self.active:
            if QMessageBox.question(self, APP_NAME, "Conversion is still running. Stop and quit?") \
                    != QMessageBox.Yes:
                e.ignore()
                return
            self.cancel()
            self.pool.waitForDone(5000)
        self._save_settings()
        e.accept()


def main():
    if IS_WIN:
        try:  # own taskbar icon instead of the generic Python one
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Nova.AudioConverter")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    apply_dark_theme(app)
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        w.add_paths(sys.argv[1:])
    QTimer.singleShot(1000, w.update_startup)     # last update's result; optional update check
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
