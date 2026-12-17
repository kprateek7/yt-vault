# YT Vault

A lightweight, ad-free native Windows desktop app for backing up your favorite YouTube videos, Shorts, and playlists to your hard disk.

## Prerequisites

- **Python 3.10+** (with Tkinter, included in standard Windows Python installers)
- **FFmpeg** (optional, recommended for merging high-resolution MP4 video + audio and MP3 extraction — e.g. `winget install Gyan.FFmpeg`)

## How to Run

Double-click **`Launch YT Vault.bat`** in this folder. On first run, it automatically creates a virtual environment in `%LOCALAPPDATA%\YTVault\venv`, installs `yt-dlp[default]`, `deno`, and `customtkinter`, and opens the app.

## Features

- **Paste & Add**: Copy any YouTube link (or multiple links at once) and click **Paste & Add**, or paste directly into the box and press **Enter**.
- **Auto-scroll Queue**: Automatically scrolls to the newest added video in your download list.
- **Auto-watch Clipboard**: Toggle the switch on to automatically add every YouTube link you copy from your browser straight into your download list.
- **Single Video by Default + Mix/Playlist Toggle**: Pasting a normal video link (even one copied from a YouTube Mix/Radio with `&list=RD...`) downloads just that single video. Turn on **Download full Mix / Playlist** when you want to queue an entire Mix or playlist.
- **Persistent Queue**: Your download list and folder preferences are saved automatically between sessions (`%LOCALAPPDATA%\YTVault`).
- **Skip Already Downloaded**: Uses a `downloaded_archive.txt` file in your save folder so you never accidentally re-download the same video twice.
- **Quality Choices**: Best Quality (MP4), 1080p, 720p, 480p, or Audio Only (MP3).
- **One-click yt-dlp Update**: Click **Update yt-dlp** in the top-right whenever YouTube changes its backend.
