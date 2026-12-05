"""What the page can call. The page only sends game ids; links and commands are built here."""
import json
import os
import shutil
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor

from . import accounts as A, jobs as J
from .more import MORE
from .paths import DATA, GAMES, spawn
from .providers import ALL as MAIN, norm

ALL = MAIN + MORE
PRIVATE = ("ref", "aumid", "logo", "steam_edition", "launch", "cave", "path")
SHARED = ("installed", "progress", "covers", "hero", "dir", "size", "minutes", "last", "direct", "own")


class Api:
    def __init__(self, dry=False):
        self._dry = dry                          # dry: report commands instead of running them
        self._window = None
        self._lock = threading.Lock()
        self._by_id = {p.id: p for p in ALL}
        self._games = {}
        self._qr = A.SteamQr()
        self._signed = {s: A.signed(s) for s in A.STORES}
        self._file = os.path.join(DATA, "settings.json")
        self._cfg = {"connected": [], "fav": [], "last": {}, "custom": []}
        try:
            with open(self._file, encoding="utf-8") as f:
                self._cfg.update(json.load(f))
        except (OSError, ValueError):
            pass
        self._cfg["prefs"] = {"theme": "white", "unit": "MB", "limit": 0, **self._cfg.get("prefs", {})}
        self._jobs = J.Jobs(self._cfg["prefs"]["limit"])

    def _save(self):
        os.makedirs(DATA, exist_ok=True)
        tmp = self._file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._cfg, f, ensure_ascii=False)
        os.replace(tmp, self._file)

    def _active(self):
        return [p for p in ALL if p.id in self._cfg["connected"] and (self._signed.get(p.id) or p.client())]

    def _custom(self):
        base = MAIN[0].game                      # same record shape as every other game
        return [{**base(c["id"], c["title"], os.path.exists(c["path"])), "uid": f"custom:{c['id']}", "source": "custom",
                 "dir": os.path.dirname(c["path"]), "path": c["path"], "can_install": False} for c in self._cfg["custom"]]

    def state(self):
        """Everything the page draws: launchers and the games of the connected ones."""
        def scan(p):
            try:
                return p.games(), None
            except Exception as ex:
                return [], f"{type(ex).__name__}: {ex}"

        active = self._active()
        sig = self._signature(active)            # taken first, so a change during the scan is seen next poll
        with ThreadPoolExecutor(8) as ex:
            results = dict(zip([p.id for p in active], ex.map(scan, active)))
        games = [g for gs, _ in results.values() for g in gs] + self._custom()
        with self._jobs.lock:
            working = {k: v["pct"] for k, v in self._jobs.items.items()}
        own = A.load("installed.json", {})
        for g in games:
            rec = own.get(g["uid"])
            g["own"] = bool(rec and os.path.isdir(rec["dir"]))
            if g["own"]:
                g.update(installed=True, dir=rec["dir"], size=rec["size"], at=rec.get("at", 0))
            if g["uid"] in working:
                g["progress"] = working[g["uid"]]
        steam = {norm(g["title"]): g for g in results.get("steam", ([], None))[0]}
        for g in games:                          # Ubisoft games bought on Steam are handled by Steam
            twin = steam.get(norm(g["title"])) if g.get("steam_edition") else None
            if twin:
                g.update(via=twin["uid"], **{k: twin[k] for k in SHARED})
            g["fav"] = g["uid"] in self._cfg["fav"]
            g["last"] = max(g["last"], self._cfg["last"].get(g["uid"], 0))
        games.sort(key=lambda g: g["title"].lower())
        with self._lock:
            self._games = {g["uid"]: g for g in games}
        launchers = [{"id": p.id, "name": p.name, "found": bool(p.client()), "connected": p in active,
                      "package": bool(p.package),
                      "account": p.id in A.STORES, "signed": self._signed.get(p.id, False), "error": results.get(p.id, (0, None))[1]} for p in ALL]
        disk = shutil.disk_usage(os.path.splitdrive(GAMES)[0] + os.sep)
        return {"launchers": launchers, "sig": sig, "prefs": self._cfg["prefs"], "disk": {"free": disk.free, "total": disk.total},
                "games": [{k: v for k, v in g.items() if k not in PRIVATE} for g in games]}

    @staticmethod
    def _signature(active):
        out = [os.path.getmtime(f) if os.path.exists(f := os.path.join(DATA, "installed.json")) else 0]
        for p in active:
            for f in p.watch():
                try:
                    out.append(os.stat(f).st_mtime_ns)
                except OSError:
                    out.append(0)
        return str(hash(tuple(out)))

    def poll(self):
        """Cheap check the page makes every few seconds: download progress + 'did anything change'."""
        active, down = self._active(), {}
        for p in active:
            try:
                down.update({u: {"pct": pct, "eta": "", "state": "run"} for u, pct in p.downloads().items()})
            except Exception:
                pass
        items, notes = self._jobs.snapshot()
        return {"sig": self._signature(active), "notes": notes,
                "downloads": {**down, **{k: {**v, "here": True} for k, v in items.items()}}}

    def connect(self, pid, on):
        if pid not in self._by_id:
            return False
        with self._lock:
            c = [x for x in self._cfg["connected"] if x != pid]
            self._cfg["connected"] = c + [pid] if on else c
            self._save()
        if not on and self._signed.get(pid):
            if not self._dry:
                A.logout(pid)
            self._signed[pid] = False
        return True

    def favorite(self, uid, on):
        with self._lock:
            f = [x for x in self._cfg["fav"] if x != uid]
            self._cfg["fav"] = f + [uid] if on else f
            self._save()
        return True

    def _run(self, cmd):
        if self._dry:
            return {"ok": True, "dry": cmd}
        try:
            if isinstance(cmd, list):
                spawn(cmd, cwd=os.path.dirname(cmd[0]) or None)
            else:
                os.startfile(cmd)
            return {"ok": True}
        except (OSError, TypeError) as ex:
            return {"ok": False, "error": str(ex)}

    def _install(self, g):
        """Download inside GameHub when possible; None means the launcher has to do it."""
        if not g["direct"] or g["source"] not in A.STORES:
            return None
        if not self._signed[g["source"]]:
            return {"ok": False, "need": g["source"]}
        if not self._dry:
            self._jobs.download(g["uid"], g["title"])
        return {"ok": True, "here": True}

    def act(self, uid, act):
        """act: play | install | uninstall | store | folder"""
        g = self._games.get(uid)
        if g and act != "folder":
            g = self._games.get(g.get("via"), g)
        if not g:
            return {"ok": False, "error": "game not found"}
        if act == "folder":
            return self._run(g["dir"]) if os.path.isdir(g["dir"]) else {"ok": False, "error": "folder not found"}
        if act == "install":
            r = self._install(g)
            if r:
                return r
        if g["source"] == "custom":
            if act == "uninstall":               # forgets the shortcut, never touches the game's files
                with self._lock:
                    self._cfg["custom"] = [c for c in self._cfg["custom"] if c["id"] != g["gid"]]
                    self._save()
                return {"ok": True, "changed": True}
            r = self._run(g["path"]) if not g["path"].lower().endswith(".exe") else self._run([g["path"]])
        elif g.get("own") and act in ("play", "uninstall"):
            if self._dry:
                r = {"ok": True, "here": True}
            elif act == "play":
                r = A.play(g["uid"], *(g.get("launch") or ("", [])))
            else:
                r = {"ok": A.remove(g["uid"]), "changed": True}
        else:
            cmd = self._by_id[g["source"]].command(g, act)
            if not cmd:
                return {"ok": False, "error": "not supported"}
            r = self._run(cmd)
        if r["ok"] and act == "play" and not self._dry:
            with self._lock:
                self._cfg["last"][uid] = int(time.time())
                self._save()
        return r

    def pause(self, uid):
        return self._jobs.stop(uid)

    def resume(self, uid):
        x = self._jobs.items.get(uid)
        if not x or self._dry:
            return False
        self._jobs.download(uid, x["title"])
        return True

    def cancel(self, uid):
        """Stops the download and deletes what was downloaded so far."""
        return self._jobs.stop(uid, "cancel")

    def weight(self, uid, level):
        """How much of the line a download gets next to the others: 0 little, 1 equal, 2 most."""
        self._jobs.weight(uid, (0.4, 1.0, 3.0)[int(level)])
        return True

    def set_pref(self, key, value):
        ok = {"theme": value in ("white", "glass"), "unit": value in ("MB", "Mb"),
              "limit": isinstance(value, (int, float)) and 0 <= value <= 10**10}.get(key)
        if not ok:
            return False
        with self._lock:
            self._cfg["prefs"][key] = value
            self._save()
        if key == "limit":                       # bytes per second, 0 = no limit
            self._jobs.traffic.limit = value
        return True

    def steam_downloads(self):
        return self._run("steam://open/downloads")

    # accounts
    def _joined(self, store):
        self._signed[store] = A.signed(store)
        if self._signed[store]:
            self.connect(store, True)
            try:
                A.sync(store)
            except Exception:
                pass                             # the list is refreshed again at the next start
        return self._signed[store]

    def _refresh_lists(self):
        for s in A.STORES:
            try:
                A.sync(s)
            except Exception:
                pass

    def steam_qr(self, start=False):
        """The QR code to scan with Steam's phone app, and whether it was scanned."""
        if start:
            self._qr.start()
        if self._qr.state == "done" and not self._signed["steam"]:
            self._joined("steam")
        return {"state": self._qr.state, "rows": self._qr.rows}

    def steam_qr_stop(self):
        self._qr.stop()
        return True

    def _browser(self, title, url, pick):
        """The store's own page in a separate window, until `pick` finds what it waits for."""
        import webview
        done, found, busy = threading.Event(), [], threading.Lock()
        win = webview.create_window(title, url, width=560, height=800)

        def loaded():
            if found or not busy.acquire(blocking=False):
                return
            try:
                v = pick(win.get_current_url() or "", win)
                if v:
                    found.append(v)
                    win.destroy()
            except Exception:
                pass
            finally:
                busy.release()

        win.events.loaded += loaded
        win.events.closed += done.set
        done.wait(900)
        return found[0] if found else None

    def login(self, store):
        if self._dry or not self._window or store not in ("epic", "gog", "amazon"):
            return {"ok": False}
        title, url, pick, finish = A.login_page(store)
        code = self._browser(title, url, pick)
        if code:
            finish(code)
        return {"ok": bool(code) and self._joined(store)}

    def steam_library(self):
        """The account's list of games, for a computer without Steam. Signed in on Steam's own page."""
        if self._dry or not self._window:
            return {"ok": False}

        def pick(url, win):
            if not url.startswith("https://store.steampowered.com/"):
                return None
            got, ev = [], threading.Event()
            win.evaluate_js(A.STEAM_LIBRARY_JS, lambda r: (got.append(r), ev.set()))
            ev.wait(30)
            return got and got[0]
        games = self._browser("Steam", A.LOGIN["steam"][1], pick)
        if games:
            A.save("steam_games.json", games)
        return {"ok": bool(games), "count": len(games or [])}

    def add_game(self):
        """Lets the user pick any game file on the computer."""
        if not self._window:
            return {"ok": False}
        import webview
        pick = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Games (*.exe;*.lnk;*.url)",))
        if not pick:
            return {"ok": False}
        path = os.path.normpath(pick[0])
        with self._lock:
            if all(c["path"] != path for c in self._cfg["custom"]):
                self._cfg["custom"].append({"id": str(time.time_ns()), "path": path,
                                            "title": os.path.splitext(os.path.basename(path))[0]})
                self._save()
        return {"ok": True}

    def open_client(self, pid):
        p = self._by_id.get(pid)
        exe = p and p.client()
        if not exe:
            return {"ok": False, "error": "not installed"}
        return self._run(exe if exe.endswith(":") else [exe])

    def get_client(self, pid):
        """Installs the launcher itself, or opens its official site when Windows has no package for it."""
        p = self._by_id.get(pid)
        if not p:
            return {"ok": False}
        if p.package:
            if not self._dry:
                self._jobs.client(pid, p.package)
            return {"ok": True, "here": True}
        if not self._dry:
            webbrowser.open(p.site)
        return {"ok": True}

    def _image(self, source, gid, name):
        """Local artwork file for the page, limited to what the launchers list."""
        if source == "steam" and gid.isdigit() and name in ("library_600x900.jpg", "library_hero.jpg"):
            return self._by_id["steam"].local_art(gid, name)
        if source == "xbox":
            return (self._games.get(f"xbox:{gid}") or {}).get("logo")
        return None
