"""Folder picker for a checkout or the portable Windows desktop distribution."""
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogbot.__main__ import entry, main


def launch():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    project = filedialog.askdirectory(title="Open a project in Cogbot", mustexist=True)
    if project:
        try:
            if main(["desktop", "--lite", "--repo", project]):
                raise RuntimeError("The desktop browser exited unexpectedly.")
        except Exception as exc:
            messagebox.showerror("Cogbot", str(exc))
    root.destroy()


if __name__ == "__main__":
    if sys.argv[1:]:
        entry()
    else:
        launch()
