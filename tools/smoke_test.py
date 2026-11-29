"""Quick automated check that Audio Converter still loads (no windows are shown).

Run from the repository root:   python tools/smoke_test.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
failures = []


def check(name, cond, info=""):
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{info}]"))
    if not cond:
        failures.append(name)


from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

QMessageBox.critical = staticmethod(lambda *a, **k: None)     # "FFmpeg not found" on test machines
app = QApplication([])
import audio_converter as ac  # noqa: E402
import update_dialog  # noqa: E402

settings_existed = ac.SETTINGS_FILE.exists()
win = ac.MainWindow()
check("main window builds", win.windowTitle().startswith("Audio Converter"))
check("version set", ac.APP_VERSION.count(".") == 2)
check("Updates button", win.btn_updates.text().startswith("Updates"))
cfg = ac.update_config()
check("updates come from this repo", cfg.repo == "NOva01a/Audio-Converter" and cfg.app_id == "audio-converter")
dlg = update_dialog.UpdateDialog(cfg, ac.UpdatePrefs(win), win, win.close)
check("updates window builds", dlg.windowTitle() == "Audio Converter updates")
check("source copy can't update itself", not dlg.b_check.isEnabled() and "can't update" in dlg.lbl_status.text())
check("MP3 output available", "MP3" in ac.FORMATS)
if not settings_existed:
    ac.SETTINGS_FILE.unlink(missing_ok=True)
print()
if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("All checks passed")
