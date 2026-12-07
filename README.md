# Audio Converter

A small Windows app that converts audio files, and the sound from video files, to MP3 with FFmpeg. CBR or VBR, keeps tags and cover art, drag and drop, dark theme.

## [⬇ Download: go to the Releases page](https://github.com/NOva01a/Audio-Converter/releases)

## Install
1. Download **AudioConverter v… .zip** from [Releases](https://github.com/NOva01a/Audio-Converter/releases) and unzip it.
2. Run **Setup.bat** and pick a folder. It downloads the official Python from python.org, the libraries in `requirements.txt` and FFmpeg, into a portable "AudioConverter" folder. No Python install needed, and it works with Windows Smart App Control on.

## Updates
Inside the app: **Updates…** (top right). Stable releases or test builds, update and restart, or go back to the previous version. See `README.txt` for details.

## Repository layout
```
Setup.bat, setup.ps1        the installer (setup.ps1 is also kept in the installed app folder
                            for "Repair Shortcuts.bat"; the build copies it into app/)
requirements.txt            libraries installed by setup
app/                        the program (audio_converter.py, launch.vbs, icon)
app/app_updater.py,         in-app updates, shared with Desktop Gallery and Comfy Cleaner:
  update_dialog.py,           GitHub lookup + checks, the Updates window,
  update_helper.py            and the folder swap after the app closes
tools/                      smoke_test.py, update_test.py, make_release.py (used by the build)
.github/workflows/build.yml tests on Windows; every push publishes the pre-release test-<branch>,
                            a tag v<APP_VERSION> publishes a release
```
