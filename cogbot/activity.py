"""Bounded in-memory tool events for the current interactive session."""
import json
import threading
import time

from . import sessions


class Timeline:
    def __init__(self, opts, notify=None):
        self.opts, self.notify = opts, notify
        self.rows = []
        self.serial = 0
        self.lock = threading.Lock()

    def preview(self, value):
        if sessions.sensitive(value, self.opts):
            return "[sensitive details withheld]"
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False, default=str)
        return value[:2400] + ("…" if len(value) > 2400 else "")

    def start(self, name, args):
        with self.lock:
            self.serial += 1
            row = dict(id=self.serial, name=self.preview(name), args=self.preview(args),
                       status="running", start=time.time(), detail="")
            self.rows = self.rows[-79:] + [row]
        if self.notify:
            self.notify(row.copy())
        return row

    def finish(self, row, detail, failed=False):
        with self.lock:
            row.update(detail=self.preview(detail), status="failed" if failed else "completed",
                       elapsed=round(time.time()-row["start"], 2))
        if self.notify:
            self.notify(row.copy())

    def snapshot(self):
        with self.lock:
            return [row.copy() for row in self.rows]

    def clear(self):
        with self.lock:
            self.rows.clear()
