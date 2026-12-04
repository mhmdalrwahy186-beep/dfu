"""SoundCloud MP3 - paste a link, pick a folder, get MP3s.

Run without arguments for the window. Two extra modes exist for testing:
  --selftest REPORT.json          checks FFmpeg, yt-dlp and Tk, writes a report
  --cli URL FOLDER REPORT.json    downloads without a window, writes a report
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading

# A windowed EXE has no console: give print()/yt-dlp somewhere harmless to write.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import scmp3_core as core  # noqa: E402

APP_NAME = "SoundCloud MP3"
ORANGE = "#FF5500"
ORANGE_DARK = "#E64A00"


# --------------------------------------------------------------------------
# Non-GUI modes (used by the installer self-test and CI)
# --------------------------------------------------------------------------

def run_selftest(report_path: str) -> int:
    report = {"ok": False, "checks": {}}
    try:
        import yt_dlp
        report["checks"]["yt_dlp"] = yt_dlp.version.__version__
        ff = core.find_ffmpeg_dir()
        report["checks"]["ffmpeg_dir"] = ff
        if not ff:
            raise RuntimeError("FFmpeg not found")
        exe = ".exe" if os.name == "nt" else ""
        for tool in ("ffmpeg", "ffprobe"):
            out = subprocess.run([os.path.join(ff, tool + exe), "-version"], capture_output=True,
                                 text=True, timeout=60)
            if out.returncode != 0:
                raise RuntimeError(f"{tool} did not run")
            report["checks"][tool] = out.stdout.splitlines()[0]
        enc = subprocess.run([os.path.join(ff, "ffmpeg" + exe), "-hide_banner", "-encoders"],
                             capture_output=True, text=True, timeout=60).stdout
        if "libmp3lame" not in enc:
            raise RuntimeError("FFmpeg has no MP3 encoder (libmp3lame)")
        report["checks"]["libmp3lame"] = True
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        report["checks"]["tk"] = str(tkinter.TkVersion)
        root.destroy()
        report["checks"]["arabic_filename"] = core.Downloader.clean("أغنية عربية / test?")
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["error"] = repr(exc)
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    return 0 if report["ok"] else 1


def run_cli(url: str, dest: str, report_path: str) -> int:
    core.hide_child_console_windows()
    events = []
    dl = core.Downloader(url, dest, on_event=lambda kind, **kw: events.append(kind))
    report = {"url": url, "dest": dest}
    try:
        summary = dl.run()
        report.update({
            "ok": True,
            "playlist_title": summary.playlist_title,
            "total": summary.total,
            "results": [r.__dict__ for r in summary.results],
        })
    except Exception as exc:  # noqa: BLE001
        report.update({"ok": False, "error": str(exc)})
    report["log"] = dl.log_lines[-50:]
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    return 0 if report.get("ok") else 1


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------

def enable_dpi_awareness():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def set_app_id():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SoundCloudMP3.App")
        except Exception:
            pass


def open_folder(path: str):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class App:
    STATUS_ICON = {"downloaded": "✔", "exists": "•", "skipped": "–", "failed": "✖"}

    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.dest = ""
        self.total = 0
        self.finished_count = 0

        root.title(APP_NAME)
        root.resizable(False, False)
        self._set_icon()
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")
        base_font = ("Segoe UI", 10) if os.name == "nt" else ("DejaVu Sans", 10)
        self.font = base_font
        self.font_bold = (base_font[0], 10, "bold")
        self.font_big = (base_font[0], 13, "bold")
        root.option_add("*Font", base_font)
        style.configure("TLabel", font=base_font)
        style.configure("TButton", font=base_font, padding=(14, 4))
        style.configure("Accent.Horizontal.TProgressbar", troughcolor="#EEEEEE",
                        background=ORANGE, lightcolor=ORANGE, darkcolor=ORANGE, bordercolor="#DDDDDD")

        header = tk.Frame(root, bg=ORANGE, height=46)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, text="☁  " + APP_NAME, bg=ORANGE, fg="white",
                 font=(base_font[0], 13, "bold")).pack(side="left", padx=14)

        self.body = ttk.Frame(root, padding=(18, 14, 18, 16))
        self.body.pack(fill="both", expand=True)
        self.show_url_step()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._center(520, 200)

    # ---- helpers ------------------------------------------------------------
    def _set_icon(self):
        ico = os.path.join(core.resource_dir(), "icon.ico")
        try:
            if os.name == "nt" and os.path.exists(ico):
                self.root.iconbitmap(default=ico)
            else:
                png = os.path.join(core.resource_dir(), "icon.png")
                if os.path.exists(png):
                    self._icon_img = self.tk.PhotoImage(file=png)
                    self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _center(self, w, h):
        self.root.update_idletasks()
        w = max(w, self.root.winfo_reqwidth())
        h = max(h, self.root.winfo_reqheight())
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 3
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _clear(self):
        for child in self.body.winfo_children():
            child.destroy()

    # ---- step 1: URL ------------------------------------------------------------
    def show_url_step(self):
        tk, ttk = self.tk, self.ttk
        self._clear()
        ttk.Label(self.body, text="Paste a SoundCloud playlist or track URL:").pack(anchor="w")
        self.url_var = tk.StringVar()
        self.entry = ttk.Entry(self.body, textvariable=self.url_var, width=60, font=self.font)
        self.entry.pack(fill="x", pady=(6, 4), ipady=3)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self.on_next())
        self._add_paste_menu(self.entry)
        try:  # pre-fill from the clipboard when it already holds a SoundCloud link
            clip = self.root.clipboard_get().strip()
            if core.is_soundcloud_url(clip):
                self.url_var.set(clip)
                self.entry.select_range(0, "end")
        except Exception:
            pass
        self.url_error = ttk.Label(self.body, text="", foreground="#C62828")
        self.url_error.pack(anchor="w")
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Only tracks the artist allows to download are saved.",
                  foreground="#777777").pack(side="left")
        self.next_btn = ttk.Button(row, text="Next  ›", command=self.on_next, default="active")
        self.next_btn.pack(side="right")

    def _add_paste_menu(self, widget):
        menu = self.tk.Menu(widget, tearoff=0)
        menu.add_command(label="Paste", command=lambda: widget.event_generate("<<Paste>>"))
        menu.add_command(label="Select all", command=lambda: widget.select_range(0, "end"))
        widget.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    def on_next(self):
        from tkinter import filedialog

        url = core.normalize_url(self.url_var.get())
        if not core.is_soundcloud_url(url):
            self.url_error.config(text="That doesn't look like a SoundCloud link (soundcloud.com/...).")
            self.entry.focus_set()
            return
        self.url_error.config(text="")
        folder = filedialog.askdirectory(parent=self.root, title="Choose where to save the MP3 files",
                                         mustexist=True)
        if not folder:
            return
        self.dest = os.path.normpath(folder)
        self.start_download(url)

    # ---- step 2: progress ----------------------------------------------------------
    def show_progress_step(self):
        tk, ttk = self.tk, self.ttk
        self._clear()
        self.headline = ttk.Label(self.body, text="Reading link…", font=self.font_big)
        self.headline.pack(anchor="w")
        self.counts = ttk.Label(self.body, text="", wraplength=500, justify="left")
        self.counts.pack(anchor="w", pady=(2, 8))

        self.overall = ttk.Progressbar(self.body, style="Accent.Horizontal.TProgressbar",
                                       mode="indeterminate", length=480, maximum=1000)
        self.overall.pack(fill="x")
        self.overall.start(12)

        self.current = ttk.Label(self.body, text="", width=62)
        self.current.pack(anchor="w", pady=(10, 2))
        self.track_bar = ttk.Progressbar(self.body, mode="determinate", length=480, maximum=1000)
        self.track_bar.pack(fill="x")
        self.stage = ttk.Label(self.body, text="", foreground="#777777")
        self.stage.pack(anchor="w", pady=(2, 8))

        list_frame = ttk.Frame(self.body)
        list_frame.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(list_frame, height=8, activestyle="none", highlightthickness=0,
                                  borderwidth=1, relief="solid", font=self.font)
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.buttons = ttk.Frame(self.body)
        self.buttons.pack(fill="x", pady=(10, 0))
        self.cancel_btn = ttk.Button(self.buttons, text="Cancel", command=self.on_cancel)
        self.cancel_btn.pack(side="right")
        self._center(560, 470)

    def start_download(self, url):
        self.show_progress_step()
        self.cancel.clear()
        self.finished_count = 0
        self.total = 0

        def emit(kind, **data):
            self.events.put((kind, data))

        def work():
            try:
                core.Downloader(url, self.dest, on_event=emit, cancel_event=self.cancel).run()
            except core.Cancelled:
                self.events.put(("cancelled", {}))
            except Exception as exc:  # noqa: BLE001
                self.events.put(("error", {"message": str(exc)}))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.root.after(80, self.poll_events)

    def _update_counts(self):
        remaining = max(self.total - self.finished_count, 0)
        self.counts.config(text=f"{self.finished_count} of {self.total} tracks done  ·  {remaining} remaining")

    def poll_events(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                getattr(self, "ev_" + kind, lambda **kw: None)(**data)
        except queue.Empty:
            pass
        if self.worker and (self.worker.is_alive() or not self.events.empty()):
            self.root.after(80, self.poll_events)

    # ---- events from the worker -------------------------------------------------------
    def ev_resolving(self):
        self.headline.config(text="Reading link…")

    def ev_start(self, total, title):
        self.total = total
        self.overall.stop()
        self.overall.config(mode="determinate", value=0)
        what = f"“{title}”" if title else "Track"
        self.headline.config(text=f"Downloading {what}" if title else "Downloading track")
        self._update_counts()

    def ev_track(self, index, total, title):
        self.current.config(text=f"Track {index} of {total}:  {title}")
        self.track_bar.config(value=0)
        self.stage.config(text="Checking download permission…")

    def ev_progress(self, fraction, stage):
        self.track_bar.config(value=int(fraction * 1000))
        self.stage.config(text=stage)
        if self.total:
            self.overall.config(value=int((self.finished_count + fraction) / self.total * 1000))

    def ev_result(self, result):
        self.finished_count += 1
        icon = self.STATUS_ICON.get(result.status, "")
        line = f"{icon} {result.index:>3}. {result.title}"
        if result.status != "downloaded":
            line += f"  —  {result.reason}"
        self.listbox.insert("end", line)
        color = {"downloaded": "#1B7F3B", "exists": "#555555", "skipped": "#A66300",
                 "failed": "#C62828"}.get(result.status)
        if color:
            self.listbox.itemconfig("end", foreground=color)
        self.listbox.see("end")
        self.track_bar.config(value=1000)
        if self.total:
            self.overall.config(value=int(self.finished_count / self.total * 1000))
        self._update_counts()

    def ev_done(self, summary):
        self.overall.config(value=1000)
        self.headline.config(text="Download Complete", foreground="#1B7F3B")
        parts = [f"{summary.count('downloaded')} downloaded"]
        if summary.count("exists"):
            parts.append(f"{summary.count('exists')} already saved")
        if summary.count("skipped"):
            parts.append(f"{summary.count('skipped')} skipped")
        if summary.count("failed"):
            parts.append(f"{summary.count('failed')} failed")
        self.counts.config(text="  ·  ".join(parts))
        self.current.config(text=f"Saved to: {self.dest}")
        self.track_bar.pack_forget()
        if summary.count("skipped"):
            self.stage.config(text="Skipped tracks are not available for download (see reasons below).")
        else:
            self.stage.config(text="")
        self._finish_buttons()
        open_folder(self.dest)

    def ev_cancelled(self):
        self.overall.stop()
        self.headline.config(text="Cancelled", foreground="#A66300")
        self.stage.config(text="")
        self._finish_buttons()

    def ev_error(self, message):
        self.overall.stop()
        self.overall.config(mode="determinate", value=0)
        self.headline.config(text="Something went wrong", foreground="#C62828")
        self.current.config(text="")
        self.stage.config(text="")
        self.listbox.insert("end", *message.splitlines())
        self._finish_buttons()

    def _finish_buttons(self):
        ttk = self.ttk
        for child in self.buttons.winfo_children():
            child.destroy()
        ttk.Button(self.buttons, text="Close", command=self.root.destroy).pack(side="right")
        ttk.Button(self.buttons, text="Download another…", command=self.restart).pack(side="right", padx=8)
        ttk.Button(self.buttons, text="Open folder", command=lambda: open_folder(self.dest)).pack(side="left")
        self.worker = None

    def restart(self):
        self.root.geometry("")
        self.show_url_step()
        self._center(520, 200)

    # ---- cancel / close ------------------------------------------------------------------
    def on_cancel(self):
        self.cancel.set()
        self.cancel_btn.config(state="disabled", text="Cancelling…")

    def on_close(self):
        from tkinter import messagebox

        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "A download is in progress. Stop and close?",
                                       parent=self.root):
                return
            self.cancel.set()
            self.root.destroy()
            os._exit(0)
        self.root.destroy()


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "--selftest":
        return run_selftest(argv[2])
    if len(argv) >= 5 and argv[1] == "--cli":
        return run_cli(argv[2], argv[3], argv[4])

    core.hide_child_console_windows()
    enable_dpi_awareness()
    set_app_id()
    import tkinter as tk

    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
