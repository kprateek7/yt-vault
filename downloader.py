"""yt-dlp wrapper for URL extraction, metadata fetching, and video downloading."""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import yt_dlp

YOUTUBE_URL_RE = re.compile(
    r"https?://(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/[^\s<>\"'\]\)]+",
    re.IGNORECASE,
)

QUALITY_OPTIONS: dict[str, dict[str, Any]] = {
    "Best Quality (MP4)": {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "audio_only": False,
    },
    "1080p (MP4)": {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "merge_output_format": "mp4",
        "audio_only": False,
    },
    "720p (MP4)": {
        "format": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        "merge_output_format": "mp4",
        "audio_only": False,
    },
    "480p (MP4)": {
        "format": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best[height<=480]/best",
        "merge_output_format": "mp4",
        "audio_only": False,
    },
    "Audio Only (MP3)": {
        "format": "bestaudio/best",
        "merge_output_format": None,
        "audio_only": True,
    },
}


class DownloadCancelled(Exception):
    """Raised when the user stops an in-progress download."""


def is_explicit_playlist(url: str) -> bool:
    """Return True only for dedicated /playlist?list=... URLs (not watch?v=...&list=...)."""
    parsed = urlparse(url)
    return parsed.path.rstrip("/").lower() == "/playlist" and "list" in parse_qs(parsed.query)


def normalize_youtube_url(url: str, include_playlist: bool = False) -> str:
    """
    Normalize YouTube URLs.
    - When include_playlist is False (default), watch links (including Mix/Radio &list=RD...)
      resolve to the single video instead of expanding into hundreds of Mix videos.
    - When include_playlist is True, watch links with &list=... keep the list parameter
      so the full Mix or playlist can be downloaded.
    - Explicit /playlist?list=... URLs are always preserved as playlists.
    """
    cleaned = url.rstrip(".,;!?")
    parsed = urlparse(cleaned)
    host = parsed.netloc.lower()
    qs = parse_qs(parsed.query)

    if "youtu.be" in host:
        video_id = parsed.path.strip("/").split("/")[0]
        if video_id:
            if include_playlist and "list" in qs and qs["list"]:
                return f"https://www.youtube.com/watch?v={video_id}&list={qs['list'][0]}"
            return f"https://www.youtube.com/watch?v={video_id}"
        return cleaned

    if "youtube.com" in host:
        path = parsed.path.rstrip("/")
        if path == "/watch" and "v" in qs and qs["v"]:
            if include_playlist and "list" in qs and qs["list"]:
                return f"https://www.youtube.com/watch?v={qs['v'][0]}&list={qs['list'][0]}"
            return f"https://www.youtube.com/watch?v={qs['v'][0]}"
        if path == "/playlist" and "list" in qs and qs["list"]:
            return f"https://www.youtube.com/playlist?list={qs['list'][0]}"

    return cleaned


def extract_youtube_urls(text: str, include_playlist: bool = False) -> list[str]:
    """Extract unique normalized YouTube URLs from arbitrary pasted text."""
    if not text:
        return []
    found = YOUTUBE_URL_RE.findall(text.strip())
    seen: set[str] = set()
    urls: list[str] = []
    for url in found:
        normalized = normalize_youtube_url(url, include_playlist=include_playlist)
        if normalized not in seen:
            seen.add(normalized)
            urls.append(normalized)
    return urls


def find_deno() -> str | None:
    """Locate Deno JS runtime (used by yt-dlp to solve YouTube challenges)."""
    venv_deno = Path(sys.executable).parent / "deno.exe"
    if venv_deno.exists():
        return str(venv_deno)
    return shutil.which("deno")


def _js_runtime_opts() -> dict[str, Any]:
    deno_path = find_deno()
    if deno_path:
        return {"js_runtimes": {"deno": {"path": deno_path}}}
    return {}


def find_ffmpeg() -> str | None:
    """Locate ffmpeg executable on PATH or common Windows install locations."""
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path

    # Check WinGet packages folder as a fallback
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_dir = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.exists():
            for match in winget_dir.glob("*FFmpeg*/*/bin/ffmpeg.exe"):
                return str(match)
            for match in winget_dir.glob("*FFmpeg*/*/*/bin/ffmpeg.exe"):
                return str(match)
    return None


def format_duration(seconds: int | float | None) -> str:
    if not seconds or seconds <= 0:
        return ""
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_bytes(num_bytes: float | int | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return ""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0:
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def fetch_metadata(url: str, include_playlist: bool = False) -> dict[str, Any]:
    """Quickly fetch title, uploader, duration, and playlist info for a URL."""
    allow_playlist = include_playlist or is_explicit_playlist(url)
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "noplaylist": not allow_playlist,
        "skip_download": True,
        "socket_timeout": 15,
        **_js_runtime_opts(),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        return {"title": url, "uploader": "", "duration": "", "is_playlist": False, "count": 1}

    is_playlist = info.get("_type") == "playlist"
    if is_playlist:
        entries = list(info.get("entries") or [])
        count = len(entries)
        title = info.get("title") or "YouTube Playlist"
        uploader = info.get("uploader") or info.get("channel") or ""
        return {
            "title": f"[Playlist • {count} videos] {title}",
            "uploader": uploader,
            "duration": f"{count} items",
            "is_playlist": True,
            "count": count,
        }

    return {
        "title": info.get("title") or url,
        "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": format_duration(info.get("duration")),
        "is_playlist": False,
        "count": 1,
    }


def download_item(
    url: str,
    download_dir: str,
    quality_label: str,
    skip_existing: bool,
    embed_metadata: bool,
    cancel_event: threading.Event,
    on_progress: Callable[[float, str, str], None],
    include_playlist: bool = False,
) -> tuple[str, str]:
    """
    Download a single YouTube URL (video or playlist).

    Returns (final_status, detail_message) where final_status is one of:
    'done', 'skipped', 'cancelled'.
    """
    out_dir = Path(download_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    preset = QUALITY_OPTIONS.get(quality_label, QUALITY_OPTIONS["Best Quality (MP4)"])
    ffmpeg_path = find_ffmpeg()

    downloaded_any = False

    def progress_hook(d: dict[str, Any]) -> None:
        nonlocal downloaded_any
        if cancel_event.is_set():
            raise DownloadCancelled("Stopped by user")

        status = d.get("status")
        if status == "downloading":
            downloaded_any = True
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            pct = (downloaded / total) if total > 0 else 0.0
            pct = max(0.0, min(1.0, pct))

            speed = d.get("speed")
            eta = d.get("eta")
            parts = [f"{pct * 100:.0f}%"]
            if speed:
                parts.append(f"{format_bytes(speed)}/s")
            if eta is not None:
                parts.append(f"ETA {format_duration(eta) or f'{int(eta)}s'}")
            on_progress(pct, "downloading", " • ".join(parts))

        elif status == "finished":
            downloaded_any = True
            on_progress(0.99, "merging", "Processing & merging...")

    def postprocessor_hook(d: dict[str, Any]) -> None:
        if cancel_event.is_set():
            raise DownloadCancelled("Stopped by user")
        if d.get("status") == "started":
            on_progress(0.99, "merging", "Finalizing file...")

    postprocessors: list[dict[str, Any]] = []
    if preset["audio_only"]:
        postprocessors.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        )
    if embed_metadata:
        postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})

    allow_playlist = include_playlist or is_explicit_playlist(url)
    ydl_opts: dict[str, Any] = {
        "format": preset["format"],
        "outtmpl": str(out_dir / "%(title)s [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": not allow_playlist,
        "ignoreerrors": False,
        "retries": 5,
        "fragment_retries": 5,
        "continuedl": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postprocessor_hook],
        "postprocessors": postprocessors,
        **_js_runtime_opts(),
    }

    if preset["merge_output_format"] and ffmpeg_path:
        ydl_opts["merge_output_format"] = preset["merge_output_format"]
    elif not ffmpeg_path and not preset["audio_only"]:
        # Graceful fallback if ffmpeg is unavailable
        ydl_opts["format"] = "best[ext=mp4]/best"

    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)

    if skip_existing:
        ydl_opts["download_archive"] = str(out_dir / "downloaded_archive.txt")

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
    except DownloadCancelled:
        return "cancelled", "Stopped"

    if not downloaded_any and skip_existing:
        return "skipped", "Already downloaded"
    return "done", "Saved to disk"
