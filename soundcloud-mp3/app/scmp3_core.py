"""Download engine for SoundCloud MP3.

Only tracks whose uploader has enabled downloads on SoundCloud are saved.
Everything else (downloads disabled, download limit reached, DRM, Go+
previews, geo-blocked, private or removed tracks) is skipped and reported.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

import yt_dlp
from yt_dlp.extractor import soundcloud as _sc
from yt_dlp.utils import DownloadError, ExtractorError, GeoRestrictedError, sanitize_filename

MP3_BITRATE = "320"
MAX_ATTEMPTS = 3
RETRY_DELAYS = (3, 8)  # seconds to wait before the 2nd and 3rd attempt
TEMP_PREFIX = ".scmp3-"
PERM_KEY = "scmp3_permission"

SOUNDCLOUD_URL_RE = re.compile(
    r"^https?://(?:(?:www|m|on|api(?:-v2)?)\.)?soundcloud\.com/\S+$|^https?://snd\.sc/\S+$",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------
# Environment helpers
# --------------------------------------------------------------------------

def resource_dir() -> str:
    """Folder holding bundled files (PyInstaller) or this source file."""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def _ffmpeg_ok(d: str) -> bool:
    exe = ".exe" if os.name == "nt" else ""
    return bool(d) and os.path.isfile(os.path.join(d, "ffmpeg" + exe)) and os.path.isfile(
        os.path.join(d, "ffprobe" + exe))


def _cache_root() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "SoundCloudMP3")


def _unpack_bundled_ffmpeg() -> str | None:
    """The EXE carries FFmpeg as a zip; unpack it once into a per-user cache.

    Unpacking on every launch would make the app slow to start, so the
    extracted copy is reused until the EXE ships a different FFmpeg.
    """
    zip_path = os.path.join(resource_dir(), "ffmpeg.zip")
    id_path = os.path.join(resource_dir(), "ffmpeg.id")
    if not os.path.isfile(zip_path):
        return None
    try:
        with open(id_path, encoding="ascii") as fh:
            ident = fh.read().strip()[:16] or "default"
    except OSError:
        ident = str(os.path.getsize(zip_path))
    root = _cache_root()
    target = os.path.join(root, "ffmpeg-" + ident)
    if _ffmpeg_ok(target) and os.path.isfile(os.path.join(target, ".complete")):
        return target
    import zipfile

    os.makedirs(root, exist_ok=True)
    staging = tempfile.mkdtemp(prefix="ffmpeg-tmp-", dir=root)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(staging)
        open(os.path.join(staging, ".complete"), "w").close()
        shutil.rmtree(target, ignore_errors=True)
        try:
            os.replace(staging, target)
        except OSError:
            if not _ffmpeg_ok(target):  # another instance may have won the race
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    for old in glob.glob(os.path.join(root, "ffmpeg-*")):  # remove copies from older versions
        if os.path.normcase(old) != os.path.normcase(target):
            shutil.rmtree(old, ignore_errors=True)
    return target if _ffmpeg_ok(target) else None


_ffmpeg_lock = threading.Lock()


def find_ffmpeg_dir() -> str | None:
    """Return the folder that holds ffmpeg(.exe) and ffprobe(.exe)."""
    with _ffmpeg_lock:
        for d in (os.environ.get("SCMP3_FFMPEG_DIR", ""),
                  os.path.join(resource_dir(), "ffmpeg"),
                  os.path.join(os.path.dirname(os.path.abspath(sys.argv[0] or ".")), "ffmpeg")):
            if _ffmpeg_ok(d):
                return d
        try:
            d = _unpack_bundled_ffmpeg()
            if d:
                return d
        except Exception:
            pass
        ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if ff and fp and os.path.dirname(ff) == os.path.dirname(fp):
            return os.path.dirname(ff)
        return None


def hide_child_console_windows() -> None:
    """In the windowed EXE, never let ffmpeg/ffprobe flash a console window."""
    if os.name != "nt" or getattr(subprocess.Popen, "_scmp3_patched", False):
        return
    create_no_window = 0x08000000
    original_init = subprocess.Popen.__init__

    def patched_init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | create_no_window
        original_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = patched_init
    subprocess.Popen._scmp3_patched = True


def normalize_url(url: str) -> str:
    url = (url or "").strip().strip('"').strip("'")
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


def is_soundcloud_url(url: str) -> bool:
    return bool(SOUNDCLOUD_URL_RE.match(normalize_url(url)))


def expand_short_link(url: str) -> str:
    """on.soundcloud.com / snd.sc share links redirect to the real page."""
    if not re.match(r"^https?://(?:on\.soundcloud\.com|snd\.sc)/", url, re.I):
        return url
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.geturl().split("?")[0]


# --------------------------------------------------------------------------
# Download-permission data from the SoundCloud API
# --------------------------------------------------------------------------

def _install_permission_hook() -> None:
    """Record SoundCloud's own `downloadable` flag on every extracted track.

    yt-dlp reads the API's track JSON but does not expose whether the uploader
    enabled downloads. We wrap its track parser so the flag is kept, and so
    tracks that are not downloadable are never resolved to media URLs.
    """
    base = _sc.SoundcloudBaseIE
    if getattr(base, "_scmp3_hooked", False):
        return
    original = base._extract_info_dict

    def hooked(self, info, full_title=None, secret_token=None, extract_flat=False):
        if extract_flat:
            return original(self, info, full_title, secret_token, extract_flat)
        perm = {
            "downloadable": bool(info.get("downloadable")),
            "has_downloads_left": info.get("has_downloads_left") is not False,
            "policy": info.get("policy"),
            "monetization": info.get("monetization_model"),
        }
        if not perm["downloadable"] or not perm["has_downloads_left"]:
            user = info.get("user") or {}
            return {
                "id": str(info.get("id")),
                "title": info.get("title") or str(info.get("id")),
                "uploader": user.get("username"),
                "webpage_url": info.get("permalink_url"),
                "formats": [],
                PERM_KEY: perm,
            }
        result = original(self, info, full_title, secret_token, extract_flat)
        result[PERM_KEY] = perm
        return result

    base._extract_info_dict = hooked
    base._scmp3_hooked = True


_install_permission_hook()


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

class SkipTrack(Exception):
    """A track that must not be downloaded (permission or access rules)."""


class Cancelled(Exception):
    pass


@dataclass
class TrackResult:
    index: int
    title: str
    status: str  # downloaded | exists | skipped | failed
    reason: str = ""
    path: str = ""


@dataclass
class Summary:
    total: int = 0
    results: list[TrackResult] = field(default_factory=list)
    playlist_title: str = ""

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


def reason_for_error(exc: BaseException) -> tuple[bool, str]:
    """Map an error to (permanent?, human readable reason)."""
    if isinstance(exc, SkipTrack):
        return True, str(exc)
    if isinstance(exc, GeoRestrictedError) or "geo restrict" in str(exc).lower() or "not available from your location" in str(exc).lower():
        return True, "Not available in your country"
    msg = str(exc)
    low = msg.lower()
    if "drm" in low:
        return True, "DRM-protected (cannot be downloaded)"
    if "http error 404" in low or "not found" in low:
        return True, "Track removed or not found"
    if "http error 401" in low or "http error 403" in low or "private" in low:
        return True, "Private or access restricted"
    if "rate limit" in low or "http error 429" in low:
        return False, "SoundCloud rate limit - try again later"
    msg = re.sub(r"^ERROR:\s*", "", msg)
    msg = re.sub(r"\[[^\]]+\]\s*\S+:\s*", "", msg, count=1)
    return False, msg.strip().splitlines()[0][:160] if msg.strip() else exc.__class__.__name__


# --------------------------------------------------------------------------
# Downloader
# --------------------------------------------------------------------------

class _QuietLogger:
    def __init__(self, sink: Callable[[str], None] | None = None):
        self.sink = sink

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        if self.sink:
            self.sink("warning: " + msg)

    def error(self, msg):
        if self.sink:
            self.sink(msg)


class Downloader:
    """Downloads one SoundCloud URL (track, playlist/album or profile).

    `on_event(kind, **data)` is called from the worker thread:
      resolving()            -- reading the URL
      start(total, title)    -- number of tracks found
      track(index, total, title)
      progress(fraction, stage)    -- current track, 0..1
      result(TrackResult)
      done(Summary)
    """

    def __init__(self, url: str, dest: str, on_event: Callable[..., None] | None = None,
                 cancel_event: threading.Event | None = None, ffmpeg_dir: str | None = None):
        self.url = normalize_url(url)
        self.dest = os.path.abspath(dest)
        self.on_event = on_event or (lambda kind, **kw: None)
        self.cancel_event = cancel_event or threading.Event()
        self.ffmpeg_dir = ffmpeg_dir or find_ffmpeg_dir()
        self.log_lines: list[str] = []

    # ---- events -----------------------------------------------------------
    def _emit(self, kind, **data):
        try:
            self.on_event(kind, **data)
        except Exception:
            pass

    def _log(self, msg):
        self.log_lines.append(msg)

    def _check_cancel(self):
        if self.cancel_event.is_set():
            raise Cancelled()

    # ---- yt-dlp -----------------------------------------------------------
    def _base_params(self) -> dict:
        params = {
            "logger": _QuietLogger(self._log),
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
            "color": "no_color",
            "windowsfilenames": True,
            "retries": 5,
            "fragment_retries": 10,
            "extractor_retries": 3,
            "socket_timeout": 30,
            "ignoreerrors": False,
            "noplaylist": False,
            "extract_flat": "in_playlist",
        }
        if self.ffmpeg_dir:
            params["ffmpeg_location"] = self.ffmpeg_dir
        return params

    def list_entries(self) -> tuple[str, list[dict]]:
        """Return (playlist title, [entry]) in playlist order."""
        url = expand_short_link(self.url)
        with yt_dlp.YoutubeDL(self._base_params()) as ydl:
            info = ydl.extract_info(url, download=False, process=False)
        return self._entries_from_info(info)

    @staticmethod
    def _entries_from_info(info: dict) -> tuple[str, list[dict]]:
        if info.get("_type") in ("playlist", "multi_video"):
            entries = [e for e in list(info.get("entries") or []) if e]
            return info.get("title") or "", entries
        return "", [info]

    def extract_track(self, entry: dict) -> dict:
        """Full track info including the SoundCloud permission flags."""
        if PERM_KEY in entry:
            return entry
        url = entry.get("url") or entry.get("webpage_url")
        with yt_dlp.YoutubeDL(self._base_params()) as ydl:
            info = ydl.extract_info(url, download=False, process=False, ie_key=entry.get("ie_key"))
        while info.get("_type") in ("url", "url_transparent"):
            with yt_dlp.YoutubeDL(self._base_params()) as ydl:
                info = ydl.extract_info(info["url"], download=False, process=False, ie_key=info.get("ie_key"))
        return info

    # ---- naming -----------------------------------------------------------
    @staticmethod
    def clean(text: str) -> str:
        text = sanitize_filename(text or "", restricted=False, is_id=False)
        text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text)  # Windows-reserved characters
        text = re.sub(r"\s+", " ", text).strip().rstrip(". ")
        if not text.strip("_-. '"):
            return "Untitled"
        return text[:150].rstrip(". ")

    def file_stem(self, index: int, total: int, info: dict, numbered: bool) -> str:
        title = (info.get("track") or info.get("title") or "Untitled").strip()
        artist = (info.get("artist") or info.get("uploader") or "").strip()
        name = title
        if artist and artist.lower() not in title.lower():
            name = f"{artist} - {title}"
        name = self.clean(name)
        if numbered:
            width = max(2, len(str(total)))
            name = f"{index:0{width}d} - {name}"
        return name

    # ---- permission checks -------------------------------------------------
    @staticmethod
    def check_permission(info: dict) -> None:
        perm = info.get(PERM_KEY)
        if perm is None:
            raise SkipTrack("Download permission could not be verified")
        if not perm.get("downloadable"):
            raise SkipTrack("Artist has not enabled downloads")
        if not perm.get("has_downloads_left"):
            raise SkipTrack("Artist's download limit has been reached")
        formats = info.get("formats") or []
        if not formats:
            raise SkipTrack("No downloadable audio available")
        full = [f for f in formats if "preview" not in str(f.get("format_id", ""))]
        if not full:
            raise SkipTrack("Only a 30-second preview is available (Go+ track)")

    # ---- per-track download ------------------------------------------------
    def _download_one(self, info: dict, final_path: str, track_no: int | None, album: str):
        tmp_dir = tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=self.dest)
        _hide(tmp_dir)
        try:
            info = dict(info)
            if track_no is not None:
                info["track_number"] = track_no
            if album:
                info.setdefault("album", album)

            def progress_hook(d):
                self._check_cancel()
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    if total:
                        frac = d.get("downloaded_bytes", 0) / total
                    elif d.get("fragment_count"):
                        frac = (d.get("fragment_index") or 0) / d["fragment_count"]
                    else:
                        frac = 0.0
                    self._emit("progress", fraction=min(frac, 1.0) * 0.85, stage="Downloading")
                elif d.get("status") == "finished":
                    self._emit("progress", fraction=0.85, stage="Converting to MP3")

            def pp_hook(d):
                self._check_cancel()
                if d.get("status") == "started":
                    stage = {
                        "ExtractAudio": "Converting to MP3",
                        "Metadata": "Writing tags",
                        "EmbedThumbnail": "Adding artwork",
                    }.get(d.get("postprocessor"), None)
                    if stage:
                        self._emit("progress", fraction=0.9, stage=stage)

            params = self._base_params()
            params.update({
                "extract_flat": False,
                "outtmpl": {"default": os.path.join(tmp_dir, "track.%(ext)s")},
                # Prefer the uploader's original file, then the best full-length stream.
                "format": "download/bestaudio[format_id!*=preview]/best[format_id!*=preview]",
                "writethumbnail": True,
                "overwrites": True,
                "progress_hooks": [progress_hook],
                "postprocessor_hooks": [pp_hook],
                "postprocessors": [
                    {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": MP3_BITRATE},
                    {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": False},
                    {"key": "EmbedThumbnail", "already_have_thumbnail": False},
                ],
            })
            with yt_dlp.YoutubeDL(params) as ydl:
                ydl.process_ie_result(info, download=True)
            produced = [p for p in glob.glob(os.path.join(tmp_dir, "*.mp3"))
                        if not p.endswith((".temp.mp3", ".orig.mp3"))]
            if not produced:
                raise DownloadError("MP3 file was not created")
            os.replace(produced[0], final_path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _process_track(self, index: int, total: int, entry: dict, numbered: bool, album: str) -> TrackResult:
        title = entry.get("title") or entry.get("url") or f"Track {index}"
        last_reason = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._check_cancel()
            try:
                info = self.extract_track(entry)
                title = info.get("title") or title
                self._log(f"track {index} permission: {info.get(PERM_KEY)}")
                self._emit("track", index=index, total=total, title=title)
                stem = self.file_stem(index, total, info, numbered)
                room = 240 - len(self.dest) - len(".mp3") - 1  # stay under Windows' 260-char path limit
                if len(stem) > room:
                    stem = stem[:max(room, 20)].rstrip(". ")
                final_path = os.path.join(self.dest, stem + ".mp3")
                if os.path.exists(final_path) and os.path.getsize(final_path) > 0:
                    return TrackResult(index, title, "exists", "Already in folder", final_path)
                self.check_permission(info)
                self._download_one(info, final_path, index if numbered else None, album)
                return TrackResult(index, title, "downloaded", "", final_path)
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - every error becomes a reported result
                permanent, last_reason = reason_for_error(exc)
                self._log(f"track {index} attempt {attempt}: {exc!r}")
                if permanent:
                    return TrackResult(index, title, "skipped", last_reason)
                if attempt < MAX_ATTEMPTS:
                    self._emit("progress", fraction=0.0, stage=f"Retrying ({attempt + 1}/{MAX_ATTEMPTS})")
                    self._sleep(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)])
        return TrackResult(index, title, "failed", last_reason or "Unknown error")

    def _sleep(self, seconds: float):
        if self.cancel_event.wait(seconds):
            raise Cancelled()

    # ---- main entry --------------------------------------------------------
    def run(self) -> Summary:
        summary = Summary()
        os.makedirs(self.dest, exist_ok=True)
        cleanup_stale_temp(self.dest)
        if not self.ffmpeg_dir:
            raise RuntimeError("FFmpeg was not found. Please reinstall SoundCloud MP3.")
        self._emit("resolving")
        entries = None
        last_exc: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._check_cancel()
            try:
                playlist_title, entries = self.list_entries()
                break
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                permanent, _ = reason_for_error(exc)
                if permanent or attempt == MAX_ATTEMPTS:
                    break
                self._sleep(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)])
        if entries is None:
            _, reason = reason_for_error(last_exc) if last_exc else (False, "Unknown error")
            raise RuntimeError(f"Could not open this SoundCloud link.\n{reason}")

        summary.total = len(entries)
        summary.playlist_title = playlist_title
        numbered = bool(playlist_title) or len(entries) > 1
        self._emit("start", total=summary.total, title=playlist_title)
        for i, entry in enumerate(entries, start=1):
            self._check_cancel()
            result = self._process_track(i, summary.total, entry, numbered, playlist_title)
            summary.results.append(result)
            self._emit("result", result=result)
        self._emit("done", summary=summary)
        return summary


def cleanup_stale_temp(dest: str) -> None:
    for d in glob.glob(os.path.join(dest, TEMP_PREFIX + "*")):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)


def _hide(path: str) -> None:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)
        except Exception:
            pass
