AUDIO CONVERTER
===============

Converts audio files (and the sound from video files) to MP3.
Input: MP3, WAV, FLAC, M4A, AAC, OGG, OPUS, WMA, AIFF, APE, WV, AC3, AMR, MKA,
DSF and more, plus MP4, MKV, MOV, AVI, WEBM and other video files.

INSTALL
  1. Unzip this folder anywhere.
  2. Double-click Setup.bat and pick a folder. An "AudioConverter" folder is created
     inside it. Setup downloads Python, the PySide6 user interface library and FFmpeg
     (about 200 MB in all), so you need to be online.
  3. Choose whether you want a desktop shortcut. A shortcut is always placed inside
     the install folder. Setup creates no Start menu entries and doesn't touch the
     registry.
  You can delete the unzipped setup files afterwards.

USE
  - Drag files or folders onto the window, or use Add files / Add folder.
  - Pick CBR (fixed bitrate, e.g. 320 kbps) or VBR (V0 = best quality).
  - Output goes next to the original file, or into a folder you choose.
  - Tags and cover art are copied across when "Keep" is ticked.
  - Hover over a failed file to see the error.

UPDATES
  Click "Updates…" (top right). It asks the app's GitHub page whether there's a newer
  version and shows what's new. "Update and restart" downloads it, checks it, closes
  the app, swaps in the new files and starts it again.
  - Only the app folder is replaced. Python, PySide6, FFmpeg and settings.json aren't
    touched. The version you had is kept (app.previous), so "Go back to the previous
    version" swaps back.
  - Stable releases or Test builds (newer, for trying changes before they're released).
  - It only connects when you check, or at start-up if you turn that on (off by
    default). "Never connect to the internet" turns it off completely.
  - Safety: only GitHub, over HTTPS; only this app's repository (fixed in the app); the
    download must match the release's checksum and may only contain the app's own
    files, or nothing changes.
  - If a new version needs different libraries it says so: run Setup again instead and
    pick the same folder.

MOVING TO ANOTHER PC
  Copy the whole AudioConverter folder. Everything it needs is inside it, and
  settings are stored in settings.json in that folder.
  Shortcuts hold fixed paths, so after copying:
    - Run "Repair Shortcuts.bat" in the folder, or
    - start the app once with app\launch.vbs; it fixes the folder shortcut, and
      the "Create desktop shortcut" button adds a desktop shortcut.

UNINSTALL
  Delete the AudioConverter folder and the desktop shortcut.

FOLDER LAYOUT
  AudioConverter\
    Audio Converter.lnk     shortcut
    Repair Shortcuts.bat
    settings.json           created on first run
    app\                    the program
    app.previous\           the version before the last update (for going back)
    python\                 private Python + PySide6
    ffmpeg\                 ffmpeg.exe / ffprobe.exe
