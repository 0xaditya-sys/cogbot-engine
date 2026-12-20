"""Folder picker for a checkout or the portable Windows desktop distribution."""
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogbot.__main__ import entry, main


def launch():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes
        # Hide only our own console when launched from Explorer.
        processes = (ctypes.c_ulong * 2)()
        if ctypes.windll.kernel32.GetConsoleProcessList(processes, 2) == 1:
            ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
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
