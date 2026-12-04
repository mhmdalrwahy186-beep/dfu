"""Render each screen of the app with simulated events and save screenshots.

Usage: python gui_screenshot.py OUT_DIR    (needs Pillow; on Linux run under Xvfb)
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import tkinter as tk  # noqa: E402

from PIL import ImageGrab  # noqa: E402

import scmp3_core as core  # noqa: E402
import soundcloud_mp3 as appmod  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
appmod.enable_dpi_awareness()
appmod.open_folder = lambda p: None
root = tk.Tk()
app = appmod.App(root)


def shot(name):
    root.lift()
    root.attributes("-topmost", True)
    root.update()
    time.sleep(0.4)
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    kw = {"xdisplay": os.environ["DISPLAY"]} if os.name != "nt" else {}
    ImageGrab.grab(bbox=(x, y, x + w, y + h), **kw).save(os.path.join(OUT, name + ".png"))


class FakeDL(core.Downloader):
    def run(self):
        R = core.TrackResult
        self._emit("resolving")
        time.sleep(0.2)
        self._emit("start", total=6, title="Summer Mix / مختارات")
        rows = [R(1, "فيروز - أغنية الصباح", "downloaded"), R(2, "Night Drive", "downloaded"),
                R(3, "Go Plus Song", "skipped", "Only a 30-second preview is available (Go+ track)"),
                R(4, "Old Track", "exists", "Already in folder")]
        for r in rows:
            self._emit("track", index=r.index, total=6, title=r.title)
            self._emit("result", result=r)
        self._emit("track", index=5, total=6, title="عمرو دياب - تملي معاك")
        self._emit("progress", fraction=0.6, stage="Downloading")
        self.cancel_event.wait(2.0)
        rows += [R(5, "عمرو دياب - تملي معاك", "downloaded"),
                 R(6, "Private Demo", "skipped", "Artist has not enabled downloads")]
        for r in rows[4:]:
            self._emit("result", result=r)
        self._emit("done", summary=core.Summary(total=6, playlist_title="Summer Mix", results=rows))


def run():
    app.url_var.set("https://soundcloud.com/some-artist/sets/summer-mix")
    shot("1_paste_url")
    app.dest = os.path.join(os.path.expanduser("~"), "Music", "SoundCloud")
    core.Downloader = FakeDL
    app.start_download("https://soundcloud.com/x/sets/y")
    root.after(1200, lambda: (shot("2_progress"), root.after(2600, finish)))


def finish():
    shot("3_complete")
    root.destroy()


root.after(600, run)
root.mainloop()
print("screenshots saved to", OUT)
