"""Downloads that run inside GameHub. The page reads `snapshot()` every few seconds."""
import re
import subprocess
import threading
import time

import psutil

from . import accounts as A
from .paths import spawn
from .traffic import Traffic

PROGRESS = re.compile(r"(?:Progress: |^\s*)(\d+[.,]\d+)(?:%| )(?:.*?ETA: (\d[\d:]+))?")


class Jobs:
    """items: uid -> {title, pct, eta, state: wait|run|paused, weight, net, disk}"""

    def __init__(self, limit=0):
        self.lock = threading.Lock()
        self.items, self.procs, self.halt = {}, {}, {}
        self.notes = []                          # finished / failed, shown once by the page
        self.traffic = Traffic(limit)

    def snapshot(self):
        with self.lock:
            notes, self.notes = self.notes, []
            return {k: dict(v) for k, v in self.items.items()}, notes

    def _save(self):
        with self.lock:
            q = {k: {x: v[x] for x in ("title", "pct", "weight", "state")} for k, v in self.items.items() if "title" in v}
        A.save("queue.json", q)

    def restore(self):
        """Downloads that were not finished when the app closed."""
        for uid, x in A.load("queue.json", {}).items():
            with self.lock:
                self.items[uid] = {**x, "state": "paused", "eta": "", "net": 0, "disk": 0}
            if x["state"] != "paused":
                self.download(uid, x["title"])

    def _end(self, uid, result):
        with self.lock:
            kept = "title" in self.items.pop(uid, {})
            self.notes.append({"uid": uid, "result": result})
        if kept:
            self._save()

    def download(self, uid, title):
        """Starts a download, or continues one that was paused."""
        with self.lock:
            old = self.items.get(uid)
            if old and (old["state"] != "paused" or uid in self.halt):
                return
            self.items[uid] = {"title": title, "pct": 0, "weight": 1.0, **(old or {}), "state": "wait", "eta": "", "net": 0, "disk": 0}
        self._save()
        threading.Thread(target=self._download, args=(uid, title), daemon=True).start()

    def _download(self, uid, title):
        store, gid = uid.split(":", 1)
        bad, code, start, sizes, done, depot = "", 1, None, {}, 0, ""
        try:
            p = A.download(store, gid, title, self.traffic.open(uid, self.items[uid]["weight"]))
            with self.lock:
                self.procs[uid] = p
                late = uid in self.halt
            if late:                             # paused before it even started
                self._kill(p)
            threading.Thread(target=self._meter, args=(uid, p), daemon=True).start()
            for line in p.stdout:
                part = re.match(r"Downloading depot (\d+)\s*$", line)
                if part:                         # Steam games come in packages; the bar shows all of them together
                    done, depot = done + sizes.get(depot, 0), part.group(1)
                    sizes = sizes or A.depot_sizes(A.home(store, title))
                m = PROGRESS.search(line)
                if m:
                    pct = min(100.0, float(m.group(1).replace(",", ".")))
                    if sum(sizes.values()):
                        pct = min(100.0, (done * 100 + sizes.get(depot, 0) * pct) / sum(sizes.values()))
                    now = time.time()
                    start = start or (now, pct)
                    left = int((now - start[0]) * (100 - pct) / (pct - start[1])) if pct > start[1] + 0.5 else 0
                    eta = m.group(2) or (f"{left // 3600:02}:{left // 60 % 60:02}:{left % 60:02}" if left else "")
                    with self.lock:
                        self.items[uid].update(pct=pct, eta=eta, state="run")
                elif re.search(r"not available from this account", line):
                    bad = "notowned"
                elif re.search(r"enter account password|InvalidPassword|no saved credentials|not logged in|AccessDenied", line, re.I):
                    bad = "signin"
                elif re.search(r"not enough (disk )?space|no space left", line, re.I):
                    bad = "space"
            code = p.wait()
        except Exception:
            bad = bad or "error"
        self.traffic.close(uid)
        with self.lock:
            self.procs.pop(uid, None)
            halt = self.halt.get(uid)
        try:
            if halt == "quit":
                return
            if halt == "cancel":
                return self._discard(uid, title)
            if halt:
                with self.lock:
                    self.items[uid].update(state="paused", eta="", net=0, disk=0)
                return self._save()
            d = "" if code or bad else A.find_dir(store, gid, title)
            if d:
                A.remember(uid, d, title)
                return self._end(uid, "done")
            if bad in ("notowned", "signin"):
                return self._end(uid, bad)
            with self.lock:                      # no internet or no space: it waits, nothing is lost
                self.items[uid].update(state="paused", eta="", net=0, disk=0)
                self.notes.append({"uid": uid, "result": bad or "error"})
            self._save()
        except Exception:
            self._end(uid, "error")
        finally:
            with self.lock:
                self.halt.pop(uid, None)

    def _discard(self, uid, title):
        """Cancelled: what was downloaded goes away, unless the game was installed and this was only an update."""
        if uid not in A.load("installed.json", {}):
            A.wipe(A.home(uid.split(":")[0], title))
        self._end(uid, "cancelled")

    def _meter(self, uid, p):
        """Speed of this game on the line, and how fast it is written to the disk."""
        tree, old, n, lane = {}, [], 0, self.traffic.lanes.get(uid)
        try:
            while lane and p.poll() is None:
                if n % 8 == 0:                   # some tools work through child processes
                    top = psutil.Process(p.pid)
                    tree = {x.pid: tree.get(x.pid, x) for x in [top, *top.children(recursive=True)]}
                n, disk = n + 1, 0
                for x in tree.values():
                    try:
                        disk += x.io_counters().write_bytes
                    except psutil.Error:
                        pass
                old = old[-2:] + [(time.perf_counter(), disk)]
                if len(old) > 1:
                    with self.lock:
                        if uid in self.items:
                            self.items[uid].update(net=lane.speed, disk=max(0, old[-1][1] - old[0][1]) / (old[-1][0] - old[0][0]))
                time.sleep(0.5)
        except psutil.Error:
            pass                                 # the download just ended

    @staticmethod
    def _kill(p):
        try:
            tree = psutil.Process(p.pid).children(recursive=True) + [psutil.Process(p.pid)]
        except psutil.Error:
            return
        for x in tree:
            try:
                x.kill()
            except psutil.Error:
                pass

    def stop(self, uid, how="pause"):
        """pause keeps everything for later, cancel deletes it."""
        with self.lock:
            x = self.items.get(uid)
            if not x or "title" not in x:
                return False
            idle = x["state"] == "paused" and uid not in self.halt
            self.halt[uid] = how
            p = self.procs.get(uid)
        if idle:
            if how == "cancel":
                self._discard(uid, x["title"])
            with self.lock:
                self.halt.pop(uid, None)
        elif p:
            self._kill(p)
        return True

    def weight(self, uid, w):
        with self.lock:
            if uid in self.items:
                self.items[uid]["weight"] = w
        lane = self.traffic.lanes.get(uid)
        if lane:
            lane.weight = w
        self._save()

    def close(self):
        """App is closing. The downloads continue from the same place next time."""
        for uid, p in list(self.procs.items()):
            self.halt[uid] = "quit"
            self._kill(p)

    def client(self, pid, package):
        """Installs a launcher from Microsoft's package list."""
        uid = "client:" + pid

        def work():
            try:
                p = spawn(["winget", "install", "--id", package, "-e", "--silent", "--accept-package-agreements",
                           "--accept-source-agreements", "--disable-interactivity"], creationflags=A.NO_WINDOW,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._end(uid, "done" if p.wait() == 0 else "error")
            except OSError:
                self._end(uid, "error")
        with self.lock:
            if uid in self.items:
                return
            self.items[uid] = {"pct": 0, "eta": "", "state": "run"}
        threading.Thread(target=work, daemon=True).start()
