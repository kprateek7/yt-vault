"""YT Vault — Native Windows desktop app to queue and download YouTube videos locally."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from downloader import (
    QUALITY_OPTIONS,
    download_item,
    extract_youtube_urls,
    fetch_metadata,
    find_ffmpeg,
)
from storage import load_queue, load_settings, save_queue, save_settings

STATUS_STYLE: dict[str, tuple[str, str]] = {
    "queued": ("Queued", "#3B82F6"),
    "fetching": ("Loading...", "#8B5CF6"),
    "downloading": ("Downloading", "#F59E0B"),
    "merging": ("Finalizing", "#F59E0B"),
    "done": ("Done", "#10B981"),
    "skipped": ("Already Saved", "#14B8A6"),
    "cancelled": ("Stopped", "#6B7280"),
    "error": ("Failed", "#EF4444"),
}


class QueueRow(ctk.CTkFrame):
    """Visual card representing a single video/playlist in the download queue."""

    def __init__(
        self,
        master: Any,
        item: dict[str, Any],
        on_remove: Any,
    ) -> None:
        super().__init__(master, corner_radius=10, fg_color=("#F3F4F6", "#1F242D"))
        self.item_id = item["id"]
        self.on_remove = on_remove

        self.grid_columnconfigure(0, weight=1)

        # Top row: title + status badge + remove button
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 2))
        top.grid_columnconfigure(0, weight=1)

        self.title_label = ctk.CTkLabel(
            top,
            text=item.get("title") or item["url"],
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
            justify="left",
        )
        self.title_label.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.badge_label = ctk.CTkLabel(
            top,
            text="Queued",
            font=ctk.CTkFont(size=11, weight="bold"),
            corner_radius=6,
            fg_color="#3B82F6",
            text_color="#FFFFFF",
            padx=8,
            pady=2,
        )
        self.badge_label.grid(row=0, column=1, padx=(0, 8))

        self.remove_btn = ctk.CTkButton(
            top,
            text="✕",
            width=26,
            height=24,
            corner_radius=6,
            fg_color="transparent",
            hover_color=("#E5E7EB", "#374151"),
            text_color=("#6B7280", "#9CA3AF"),
            command=lambda: self.on_remove(self.item_id),
        )
        self.remove_btn.grid(row=0, column=2)

        # Subtitle row: uploader / duration / url + live detail
        meta_row = ctk.CTkFrame(self, fg_color="transparent")
        meta_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        meta_row.grid_columnconfigure(0, weight=1)

        self.subtitle_label = ctk.CTkLabel(
            meta_row,
            text=self._format_subtitle(item),
            font=ctk.CTkFont(size=11),
            text_color=("#6B7280", "#9CA3AF"),
            anchor="w",
        )
        self.subtitle_label.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.detail_label = ctk.CTkLabel(
            meta_row,
            text=item.get("detail", "Queued"),
            font=ctk.CTkFont(size=11),
            text_color=("#4B5563", "#D1D5DB"),
            anchor="e",
        )
        self.detail_label.grid(row=0, column=1, sticky="e")

        # Progress bar
        self.progress_bar = ctk.CTkProgressBar(
            self,
            height=6,
            corner_radius=3,
            progress_color="#3B82F6",
        )
        self.progress_bar.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.progress_bar.set(float(item.get("progress", 0.0)))

        self.refresh(item)

    @staticmethod
    def _format_subtitle(item: dict[str, Any]) -> str:
        parts: list[str] = []
        if item.get("uploader"):
            parts.append(item["uploader"])
        if item.get("duration"):
            parts.append(item["duration"])
        url = item.get("url", "")
        if parts:
            return " • ".join(parts) + f"  —  {url}"
        return url

    def refresh(self, item: dict[str, Any]) -> None:
        title = item.get("title") or item["url"]
        if len(title) > 95:
            title = title[:92] + "..."
        self.title_label.configure(text=title)

        subtitle = self._format_subtitle(item)
        if len(subtitle) > 110:
            subtitle = subtitle[:107] + "..."
        self.subtitle_label.configure(text=subtitle)

        status = item.get("status", "queued")
        label_text, color = STATUS_STYLE.get(status, ("Queued", "#3B82F6"))
        self.badge_label.configure(text=label_text, fg_color=color)
        self.detail_label.configure(text=item.get("detail", label_text))

        progress = float(item.get("progress", 0.0))
        if status in ("done", "skipped"):
            progress = 1.0
        self.progress_bar.set(max(0.0, min(1.0, progress)))
        self.progress_bar.configure(progress_color=color)

        is_busy = status in ("downloading", "merging")
        self.remove_btn.configure(state="disabled" if is_busy else "normal")


class YTVaultApp(ctk.CTk):
    """Main desktop window for YT Vault."""

    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("YT Vault — YouTube Video Downloader")
        self.geometry("920x700")
        self.minsize(780, 580)

        self.settings: dict[str, Any] = load_settings()
        self.items: list[dict[str, Any]] = load_queue()
        self.rows: dict[str, QueueRow] = {}
        self.ui_events: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.is_downloading = False
        self.cancel_event = threading.Event()
        self.last_clipboard_text = ""

        self._build_ui()
        self._render_all_rows()
        self._update_counts_and_buttons()

        # Start event loop polling and clipboard watcher
        self.after(60, self._poll_ui_events)
        self.after(800, self._poll_clipboard)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # ── 1. Header ────────────────────────────────────────────────────────
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            title_box,
            text="YT Vault",
            font=ctk.CTkFont(size=24, weight="bold"),
        ).pack(side="left")

        ctk.CTkLabel(
            title_box,
            text="Save your favorite YouTube videos to your hard disk",
            font=ctk.CTkFont(size=12),
            text_color=("#6B7280", "#9CA3AF"),
        ).pack(side="left", padx=(12, 0), pady=(4, 0))

        right_header = ctk.CTkFrame(header, fg_color="transparent")
        right_header.grid(row=0, column=1, sticky="e")

        ffmpeg_ok = find_ffmpeg() is not None
        ctk.CTkLabel(
            right_header,
            text="FFmpeg Ready" if ffmpeg_ok else "FFmpeg Not Found",
            font=ctk.CTkFont(size=11, weight="bold"),
            corner_radius=6,
            fg_color="#065F46" if ffmpeg_ok else "#92400E",
            text_color="#D1FAE5" if ffmpeg_ok else "#FEF3C7",
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 8))

        self.update_btn = ctk.CTkButton(
            right_header,
            text="Update yt-dlp",
            width=110,
            height=28,
            corner_radius=6,
            fg_color=("#E5E7EB", "#2A303C"),
            hover_color=("#D1D5DB", "#374151"),
            text_color=("#111827", "#E5E7EB"),
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._update_ytdlp,
        )
        self.update_btn.pack(side="left")

        # ── 2. Link Input Card ───────────────────────────────────────────────
        input_card = ctk.CTkFrame(self, corner_radius=12, fg_color=("#FFFFFF", "#161B22"))
        input_card.grid(row=1, column=0, sticky="ew", padx=20, pady=(4, 8))
        input_card.grid_columnconfigure(0, weight=1)

        input_row = ctk.CTkFrame(input_card, fg_color="transparent")
        input_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 8))
        input_row.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            input_row,
            height=40,
            corner_radius=8,
            placeholder_text="Paste a YouTube link here (video, Short, or playlist) and press Enter...",
            font=ctk.CTkFont(size=13),
        )
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _e: self._add_from_entry())

        ctk.CTkButton(
            input_row,
            text="Add",
            width=76,
            height=40,
            corner_radius=8,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._add_from_entry,
        ).grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(
            input_row,
            text="Paste & Add",
            width=126,
            height=40,
            corner_radius=8,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._paste_and_add,
        ).grid(row=0, column=2)

        options_row = ctk.CTkFrame(input_card, fg_color="transparent")
        options_row.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))

        self.watch_clipboard_var = ctk.BooleanVar(
            value=bool(self.settings.get("watch_clipboard", False))
        )
        ctk.CTkSwitch(
            options_row,
            text="Auto-add YouTube links when I copy them",
            variable=self.watch_clipboard_var,
            font=ctk.CTkFont(size=12),
            command=self._on_settings_changed,
        ).pack(side="left", padx=(0, 20))

        self.include_playlist_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(
            options_row,
            text="Download full Mix / Playlist",
            variable=self.include_playlist_var,
            font=ctk.CTkFont(size=12),
        ).pack(side="left")

        ctk.CTkLabel(
            options_row,
            text="Tip: Paste multiple links at once!",
            font=ctk.CTkFont(size=11),
            text_color=("#6B7280", "#9CA3AF"),
        ).pack(side="right")

        # ── 3. Save Folder & Quality Settings ────────────────────────────────
        settings_card = ctk.CTkFrame(self, corner_radius=12, fg_color=("#FFFFFF", "#161B22"))
        settings_card.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 10))
        settings_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            settings_card,
            text="Save to:",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).grid(row=0, column=0, padx=(14, 8), pady=(12, 8), sticky="w")

        self.dir_var = ctk.StringVar(value=self.settings["download_dir"])
        self.dir_entry = ctk.CTkEntry(
            settings_card,
            textvariable=self.dir_var,
            height=32,
            state="readonly",
            font=ctk.CTkFont(size=12),
        )
        self.dir_entry.grid(row=0, column=1, sticky="ew", pady=(12, 8), padx=(0, 8))

        ctk.CTkButton(
            settings_card,
            text="Browse",
            width=80,
            height=32,
            fg_color=("#E5E7EB", "#2A303C"),
            hover_color=("#D1D5DB", "#374151"),
            text_color=("#111827", "#E5E7EB"),
            command=self._browse_folder,
        ).grid(row=0, column=2, pady=(12, 8), padx=(0, 6))

        ctk.CTkButton(
            settings_card,
            text="Open Folder",
            width=96,
            height=32,
            fg_color=("#E5E7EB", "#2A303C"),
            hover_color=("#D1D5DB", "#374151"),
            text_color=("#111827", "#E5E7EB"),
            command=self._open_download_folder,
        ).grid(row=0, column=3, pady=(12, 8), padx=(0, 14))

        # Second row of settings: quality + checkboxes
        prefs_row = ctk.CTkFrame(settings_card, fg_color="transparent")
        prefs_row.grid(row=1, column=0, columnspan=4, sticky="ew", padx=14, pady=(0, 12))

        ctk.CTkLabel(
            prefs_row,
            text="Quality:",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(side="left", padx=(0, 8))

        self.quality_var = ctk.StringVar(value=self.settings["quality"])
        ctk.CTkOptionMenu(
            prefs_row,
            values=list(QUALITY_OPTIONS.keys()),
            variable=self.quality_var,
            width=185,
            height=30,
            command=lambda _v: self._on_settings_changed(),
        ).pack(side="left", padx=(0, 20))

        self.skip_existing_var = ctk.BooleanVar(
            value=bool(self.settings.get("skip_existing", True))
        )
        ctk.CTkCheckBox(
            prefs_row,
            text="Skip already downloaded",
            variable=self.skip_existing_var,
            font=ctk.CTkFont(size=12),
            command=self._on_settings_changed,
        ).pack(side="left", padx=(0, 18))

        self.embed_meta_var = ctk.BooleanVar(
            value=bool(self.settings.get("embed_metadata", True))
        )
        ctk.CTkCheckBox(
            prefs_row,
            text="Embed title & channel metadata",
            variable=self.embed_meta_var,
            font=ctk.CTkFont(size=12),
            command=self._on_settings_changed,
        ).pack(side="left")

        # ── 4. Queue List ────────────────────────────────────────────────────
        queue_container = ctk.CTkFrame(self, corner_radius=12, fg_color=("#FFFFFF", "#161B22"))
        queue_container.grid(row=3, column=0, sticky="nsew", padx=20, pady=(0, 10))
        queue_container.grid_columnconfigure(0, weight=1)
        queue_container.grid_rowconfigure(1, weight=1)

        q_header = ctk.CTkFrame(queue_container, fg_color="transparent")
        q_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        q_header.grid_columnconfigure(0, weight=1)

        self.queue_title_label = ctk.CTkLabel(
            q_header,
            text="Download List (0)",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        )
        self.queue_title_label.grid(row=0, column=0, sticky="w")

        q_actions = ctk.CTkFrame(q_header, fg_color="transparent")
        q_actions.grid(row=0, column=1, sticky="e")

        self.retry_btn = ctk.CTkButton(
            q_actions,
            text="Retry Failed",
            width=92,
            height=28,
            fg_color=("#E5E7EB", "#2A303C"),
            hover_color=("#D1D5DB", "#374151"),
            text_color=("#111827", "#E5E7EB"),
            font=ctk.CTkFont(size=11),
            command=self._retry_failed,
        )
        self.retry_btn.pack(side="left", padx=(0, 6))

        self.clear_done_btn = ctk.CTkButton(
            q_actions,
            text="Clear Done",
            width=86,
            height=28,
            fg_color=("#E5E7EB", "#2A303C"),
            hover_color=("#D1D5DB", "#374151"),
            text_color=("#111827", "#E5E7EB"),
            font=ctk.CTkFont(size=11),
            command=self._clear_done,
        )
        self.clear_done_btn.pack(side="left", padx=(0, 6))

        self.clear_all_btn = ctk.CTkButton(
            q_actions,
            text="Clear All",
            width=76,
            height=28,
            fg_color=("#FEE2E2", "#3B1D24"),
            hover_color=("#FECACA", "#5C2632"),
            text_color=("#B91C1C", "#FCA5A5"),
            font=ctk.CTkFont(size=11),
            command=self._clear_all,
        )
        self.clear_all_btn.pack(side="left")

        self.scroll_frame = ctk.CTkScrollableFrame(
            queue_container,
            fg_color="transparent",
            corner_radius=8,
        )
        self.scroll_frame.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 10))
        self.scroll_frame.grid_columnconfigure(0, weight=1)

        self.empty_label = ctk.CTkLabel(
            self.scroll_frame,
            text="Your download list is empty.\nPaste a YouTube link above or click 'Paste & Add' to queue videos.",
            font=ctk.CTkFont(size=13),
            text_color=("#6B7280", "#6B7280"),
            justify="center",
        )

        # ── 5. Bottom Action Bar ─────────────────────────────────────────────
        footer = ctk.CTkFrame(self, corner_radius=12, fg_color=("#FFFFFF", "#161B22"))
        footer.grid(row=4, column=0, sticky="ew", padx=20, pady=(0, 16))
        footer.grid_columnconfigure(0, weight=1)

        status_col = ctk.CTkFrame(footer, fg_color="transparent")
        status_col.grid(row=0, column=0, sticky="ew", padx=14, pady=12)
        status_col.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            status_col,
            text="Ready",
            font=ctk.CTkFont(size=12),
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.overall_progress = ctk.CTkProgressBar(status_col, height=8, corner_radius=4)
        self.overall_progress.grid(row=1, column=0, sticky="ew")
        self.overall_progress.set(0.0)

        self.download_btn = ctk.CTkButton(
            footer,
            text="Download All",
            width=175,
            height=44,
            corner_radius=10,
            fg_color="#10B981",
            hover_color="#059669",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._toggle_download,
        )
        self.download_btn.grid(row=0, column=1, padx=(8, 14), pady=12)

    # ── Queue Management ─────────────────────────────────────────────────────

    def _add_from_entry(self) -> None:
        raw = self.url_entry.get().strip()
        if not raw:
            return
        added = self._add_urls_from_text(raw)
        if added > 0:
            self.url_entry.delete(0, "end")
        else:
            self._set_status("No new YouTube link found in input.")

    def _paste_and_add(self) -> None:
        try:
            clip = self.clipboard_get()
        except Exception:
            self._set_status("Clipboard is empty or has no text.")
            return

        added = self._add_urls_from_text(clip)
        if added == 0:
            self._set_status("No new YouTube links found in clipboard.")

    def _add_urls_from_text(self, text: str) -> int:
        include_playlist = bool(self.include_playlist_var.get())
        urls = extract_youtube_urls(text, include_playlist=include_playlist)
        if not urls:
            return 0

        existing_urls = {item["url"] for item in self.items}
        added_items: list[dict[str, Any]] = []

        for url in urls:
            if url in existing_urls:
                continue
            item = {
                "id": uuid.uuid4().hex[:10],
                "url": url,
                "title": url,
                "uploader": "",
                "duration": "",
                "include_playlist": include_playlist,
                "status": "fetching",
                "progress": 0.0,
                "detail": "Fetching title...",
            }
            self.items.append(item)
            existing_urls.add(url)
            added_items.append(item)

        if not added_items:
            return 0

        save_queue(self.items)
        for item in added_items:
            self._create_row(item)
            threading.Thread(
                target=self._fetch_metadata_worker,
                args=(item["id"], item["url"], item["include_playlist"]),
                daemon=True,
            ).start()

        self._scroll_to_bottom()
        self._update_counts_and_buttons()
        noun = "link" if len(added_items) == 1 else "links"
        self._set_status(f"Added {len(added_items)} {noun} to your download list.")
        return len(added_items)

    def _scroll_to_bottom(self) -> None:
        def _do_scroll() -> None:
            try:
                self.scroll_frame.update_idletasks()
                self.scroll_frame._parent_canvas.yview_moveto(1.0)
            except Exception:
                pass

        self.after(20, _do_scroll)

    def _fetch_metadata_worker(self, item_id: str, url: str, include_playlist: bool = False) -> None:
        try:
            meta = fetch_metadata(url, include_playlist=include_playlist)
            self.ui_events.put(("meta_ok", (item_id, meta)))
        except Exception:
            self.ui_events.put(("meta_fail", item_id))

    def _render_all_rows(self) -> None:
        for row in self.rows.values():
            row.destroy()
        self.rows.clear()

        if not self.items:
            self.empty_label.grid(row=0, column=0, pady=80, padx=20)
            return

        self.empty_label.grid_forget()
        for idx, item in enumerate(self.items):
            row = QueueRow(self.scroll_frame, item, on_remove=self._remove_item)
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=4)
            self.rows[item["id"]] = row

    def _create_row(self, item: dict[str, Any]) -> None:
        self.empty_label.grid_forget()
        idx = len(self.rows)
        row = QueueRow(self.scroll_frame, item, on_remove=self._remove_item)
        row.grid(row=idx, column=0, sticky="ew", padx=4, pady=4)
        self.rows[item["id"]] = row

    def _remove_item(self, item_id: str) -> None:
        item = self._find_item(item_id)
        if not item or item.get("status") in ("downloading", "merging"):
            return
        self.items = [it for it in self.items if it["id"] != item_id]
        save_queue(self.items)
        self._render_all_rows()
        self._update_counts_and_buttons()

    def _retry_failed(self) -> None:
        changed = 0
        for item in self.items:
            if item.get("status") in ("error", "cancelled"):
                item["status"] = "queued"
                item["progress"] = 0.0
                item["detail"] = "Queued"
                changed += 1
                if item["id"] in self.rows:
                    self.rows[item["id"]].refresh(item)
        if changed:
            save_queue(self.items)
            self._update_counts_and_buttons()
            self._set_status(f"Re-queued {changed} item(s). Click Download All to retry.")

    def _clear_done(self) -> None:
        self.items = [
            it for it in self.items if it.get("status") not in ("done", "skipped")
        ]
        save_queue(self.items)
        self._render_all_rows()
        self._update_counts_and_buttons()

    def _clear_all(self) -> None:
        if self.is_downloading:
            messagebox.showinfo("Downloads Active", "Stop the active download before clearing the list.")
            return
        if not self.items:
            return
        self.items.clear()
        save_queue(self.items)
        self._render_all_rows()
        self._update_counts_and_buttons()
        self._set_status("Cleared download list.")

    # ── Downloading ──────────────────────────────────────────────────────────

    def _toggle_download(self) -> None:
        if self.is_downloading:
            self.cancel_event.set()
            self._set_status("Stopping download...")
            self.download_btn.configure(state="disabled", text="Stopping...")
            return

        pending = [
            it
            for it in self.items
            if it.get("status") in ("queued", "fetching", "cancelled", "error")
        ]
        if not pending:
            self._set_status("Nothing left to download! Add more links or retry failed items.")
            return

        self.is_downloading = True
        self.cancel_event.clear()
        self.overall_progress.set(0.0)
        self.download_btn.configure(
            text="Stop Downloads",
            fg_color="#EF4444",
            hover_color="#DC2626",
        )
        self._set_controls_enabled(False)

        ids_to_run = [it["id"] for it in pending]
        cfg = {
            "download_dir": self.dir_var.get(),
            "quality": self.quality_var.get(),
            "skip_existing": self.skip_existing_var.get(),
            "embed_metadata": self.embed_meta_var.get(),
        }

        threading.Thread(
            target=self._download_queue_worker,
            args=(ids_to_run, cfg),
            daemon=True,
        ).start()

    def _download_queue_worker(self, item_ids: list[str], cfg: dict[str, Any]) -> None:
        total = len(item_ids)
        completed = 0
        failed = 0

        for idx, item_id in enumerate(item_ids, start=1):
            if self.cancel_event.is_set():
                break

            item = self._find_item(item_id)
            if not item:
                continue

            url = item["url"]
            self.ui_events.put(("item_status", (item_id, "downloading", 0.0, "Starting...")))
            self.ui_events.put(
                ("overall", ((idx - 1) / total, f"Downloading {idx} of {total}: {item.get('title', url)[:55]}"))
            )

            def on_progress(pct: float, status: str, detail: str, _id: str = item_id, _idx: int = idx) -> None:
                self.ui_events.put(("item_status", (_id, status, pct, detail)))
                overall_pct = ((_idx - 1) + pct) / total
                self.ui_events.put(("overall", (overall_pct, f"Downloading {_idx} of {total}  •  {detail}")))

            try:
                final_status, detail = download_item(
                    url=url,
                    download_dir=cfg["download_dir"],
                    quality_label=cfg["quality"],
                    skip_existing=cfg["skip_existing"],
                    embed_metadata=cfg["embed_metadata"],
                    cancel_event=self.cancel_event,
                    on_progress=on_progress,
                    include_playlist=bool(item.get("include_playlist", False)),
                )
                if final_status in ("done", "skipped"):
                    completed += 1
                    self.ui_events.put(("item_status", (item_id, final_status, 1.0, detail)))
                else:
                    self.ui_events.put(("item_status", (item_id, final_status, 0.0, detail)))
            except Exception as exc:
                failed += 1
                msg = str(exc).splitlines()[0][:80]
                self.ui_events.put(("item_status", (item_id, "error", 0.0, f"Error: {msg}")))

        self.ui_events.put(("batch_finished", (completed, failed, self.cancel_event.is_set())))

    # ── Settings & Utilities ─────────────────────────────────────────────────

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.dir_var.get() or str(Path.home()))
        if chosen:
            self.dir_var.set(chosen)
            self._on_settings_changed()

    def _open_download_folder(self) -> None:
        folder = Path(self.dir_var.get())
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    def _on_settings_changed(self) -> None:
        self.settings.update(
            {
                "download_dir": self.dir_var.get(),
                "quality": self.quality_var.get(),
                "skip_existing": self.skip_existing_var.get(),
                "embed_metadata": self.embed_meta_var.get(),
                "watch_clipboard": self.watch_clipboard_var.get(),
            }
        )
        save_settings(self.settings)

    def _update_ytdlp(self) -> None:
        self.update_btn.configure(state="disabled", text="Updating...")
        self._set_status("Updating yt-dlp to latest version...")

        def worker() -> None:
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                ok = result.returncode == 0
                self.ui_events.put(("ytdlp_updated", ok))
            except Exception:
                self.ui_events.put(("ytdlp_updated", False))

        threading.Thread(target=worker, daemon=True).start()

    # ── Main-Thread Polling ──────────────────────────────────────────────────

    def _poll_ui_events(self) -> None:
        dirty = False
        try:
            while True:
                kind, payload = self.ui_events.get_nowait()

                if kind == "meta_ok":
                    item_id, meta = payload
                    item = self._find_item(item_id)
                    if item:
                        item["title"] = meta["title"]
                        item["uploader"] = meta["uploader"]
                        item["duration"] = meta["duration"]
                        if item.get("status") == "fetching":
                            item["status"] = "queued"
                            item["detail"] = "Ready"
                        if item_id in self.rows:
                            self.rows[item_id].refresh(item)
                        dirty = True

                elif kind == "meta_fail":
                    item_id = payload
                    item = self._find_item(item_id)
                    if item and item.get("status") == "fetching":
                        item["status"] = "queued"
                        item["detail"] = "Ready (title will load on download)"
                        if item_id in self.rows:
                            self.rows[item_id].refresh(item)
                        dirty = True

                elif kind == "item_status":
                    item_id, status, progress, detail = payload
                    item = self._find_item(item_id)
                    if item:
                        item["status"] = status
                        item["progress"] = progress
                        item["detail"] = detail
                        if item_id in self.rows:
                            self.rows[item_id].refresh(item)
                        if status in ("done", "skipped", "error", "cancelled"):
                            dirty = True

                elif kind == "overall":
                    pct, msg = payload
                    self.overall_progress.set(max(0.0, min(1.0, pct)))
                    self._set_status(msg)

                elif kind == "batch_finished":
                    completed, failed, was_cancelled = payload
                    self.is_downloading = False
                    self._set_controls_enabled(True)
                    if was_cancelled:
                        self._set_status(f"Stopped. {completed} saved before stopping.")
                    elif failed:
                        self.overall_progress.set(1.0)
                        self._set_status(
                            f"Finished with {completed} saved and {failed} failed. Click 'Retry Failed' to try again."
                        )
                    else:
                        self.overall_progress.set(1.0)
                        self._set_status(f"All done! {completed} item(s) saved to {self.dir_var.get()}")
                    dirty = True

                elif kind == "ytdlp_updated":
                    ok = payload
                    self.update_btn.configure(state="normal", text="Update yt-dlp")
                    if ok:
                        self._set_status("yt-dlp updated! Restart YT Vault to use the new version.")
                    else:
                        self._set_status("Could not update yt-dlp (check your internet connection).")

        except queue.Empty:
            pass

        if dirty:
            save_queue(self.items)
            self._update_counts_and_buttons()

        self.after(60, self._poll_ui_events)

    def _poll_clipboard(self) -> None:
        if self.watch_clipboard_var.get():
            try:
                clip = self.clipboard_get()
            except Exception:
                clip = ""
            if clip and clip != self.last_clipboard_text:
                self.last_clipboard_text = clip
                urls = extract_youtube_urls(clip)
                if urls:
                    self._add_urls_from_text(clip)
        else:
            # Keep synced so turning the switch ON doesn't immediately add old clipboard content
            try:
                self.last_clipboard_text = self.clipboard_get()
            except Exception:
                pass

        self.after(800, self._poll_clipboard)

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _find_item(self, item_id: str) -> dict[str, Any] | None:
        for item in self.items:
            if item["id"] == item_id:
                return item
        return None

    def _set_status(self, msg: str) -> None:
        self.status_label.configure(text=msg)

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.clear_all_btn.configure(state=state)

    def _update_counts_and_buttons(self) -> None:
        total = len(self.items)
        pending = sum(
            1
            for it in self.items
            if it.get("status") in ("queued", "fetching", "cancelled", "error")
        )
        done = sum(1 for it in self.items if it.get("status") in ("done", "skipped"))
        failed = sum(1 for it in self.items if it.get("status") in ("error", "cancelled"))

        self.queue_title_label.configure(
            text=f"Download List ({total} total • {pending} pending • {done} done)"
        )
        self.retry_btn.configure(state="normal" if (failed and not self.is_downloading) else "disabled")
        self.clear_done_btn.configure(state="normal" if done else "disabled")

        if not self.is_downloading:
            label = f"Download All ({pending})" if pending else "Download All"
            self.download_btn.configure(
                text=label,
                fg_color="#10B981",
                hover_color="#059669",
                state="normal" if pending else "disabled",
            )

    def _on_close(self) -> None:
        if self.is_downloading:
            if not messagebox.askyesno(
                "Download in Progress",
                "A download is currently running. Stop and close YT Vault?",
            ):
                return
            self.cancel_event.set()
        save_queue(self.items)
        save_settings(self.settings)
        self.destroy()


def main() -> None:
    app = YTVaultApp()
    app.mainloop()


if __name__ == "__main__":
    main()
