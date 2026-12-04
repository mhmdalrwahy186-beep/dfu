# SoundCloud MP3

A small Windows app: paste a SoundCloud playlist or track link, pick a folder, get numbered MP3s with titles, artists and artwork.

## Install (one time, about 3–6 minutes)

**Option A: double-click**

1. Download this folder: [ZIP of this branch](https://github.com/mhmdalrwahy186-beep/dfu/archive/refs/heads/claude/soundcloud-mp3-downloader-b4ov1l.zip), then right-click the ZIP and choose **Extract All**.
2. Open `soundcloud-mp3` and double-click **`Install SoundCloud MP3.bat`**.
   If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**. This appears because the file came from the internet.

**Option B: one line.** Press <kbd>Win</kbd>+<kbd>R</kbd>, paste this, then press Enter:

```
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/mhmdalrwahy186-beep/dfu/claude/soundcloud-mp3-downloader-b4ov1l/soundcloud-mp3/installer/web-install.ps1 | iex"
```

The installer does everything by itself, without admin rights:

| Step | What happens |
|---|---|
| Check Windows | Windows 10 or 11, 64-bit, enough free disk space |
| Python | Uses an installed Python 3.10–3.14 if there is one, otherwise installs a private copy from python.org (its signature is checked). Python is only used to build the app. |
| Packages | yt-dlp, PyInstaller and Pillow, installed into a private environment |
| FFmpeg | Downloaded and checked against its SHA-256 checksum, then bundled inside the EXE |
| Build | A standalone `SoundCloud MP3.exe` (no console window) with an orange cloud icon |
| Install | `%LOCALAPPDATA%\Programs\SoundCloud MP3\`, plus a **SoundCloud MP3** shortcut on the desktop and in the Start menu |
| Test | Runs the EXE's self-test (FFmpeg, MP3 encoder, Tk window, Arabic filenames) |

A setup log is saved to `%LOCALAPPDATA%\SoundCloudMP3-build\install-log.txt`. Run the installer again at any time to update yt-dlp and rebuild.

## Use

1. Double-click **SoundCloud MP3** on the desktop.
2. Paste a playlist, album or track link. A link already on the clipboard is filled in for you. Click **Next**.
3. Choose a folder.
4. The window shows progress: the current track, how many are done and how many remain.
5. When it finishes you see **Download Complete**, and the folder opens.

## What gets downloaded

* **Only tracks the artist allows you to download.** The app reads SoundCloud's own "downloads enabled" setting for each track. These tracks are skipped and listed with the reason:
  * The artist has not enabled downloads
  * The artist's download limit has been reached
  * Go+ tracks that only offer a 30-second preview
  * DRM-protected tracks
  * Tracks blocked in your country
  * Private or removed tracks
  The app never bypasses any of these restrictions.
* **MP3 at 320 kbps.** Audio is encoded to MP3 at 320 kbps. If the source is already MP3, it is kept as-is rather than re-encoded. 320 kbps does not make a lower-quality source sound better.
* **Names and tags.** Files are named `01 - Artist - Title.mp3` in playlist order. A single track has no number. Title, artist, album (the playlist name), track number and cover art are written into the MP3. Arabic and English names both work.
* **Existing files are skipped**, so re-running a playlist only fetches what is missing.
* **Failed tracks are retried** up to 3 times. Network-level retries also happen within each attempt.
* No account, login or subscription is needed.

## Uninstall

In PowerShell run:

```
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\SoundCloud MP3\uninstall.ps1"
```

Your downloaded MP3s are not touched.

## Files

```
Install SoundCloud MP3.bat   double-click setup
installer/install.ps1        the setup steps described above
installer/web-install.ps1    one-line installer (Option B)
installer/uninstall.ps1      removes the app and shortcuts
app/soundcloud_mp3.py        the window (Tkinter)
app/scmp3_core.py            download engine (yt-dlp + FFmpeg)
app/make_icon.py             draws the app icon
tests/                       offline tests and a GUI screenshot script
```

Each change is built and tested on Windows Server 2022 and 2025 by `.github/workflows/soundcloud-mp3-windows.yml`, which runs this same installer.
