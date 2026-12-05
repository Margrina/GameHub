"""Direct store accounts: sign in, list, download and run games without the store's own launcher.
Passwords are only ever typed on the store's own page; the tools keep the resulting sign-in."""
import glob
import json
import os
import random
import re
import shutil
import struct
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import steam_direct
from .paths import DATA, GAMES, TOOLS, spawn
from .providers import Steam

NO_WINDOW = 0x08000000
EPIC, GOG, AMAZON = (os.path.join(DATA, n) for n in ("epic", "gog", "amazon"))
GOG_AUTH = os.path.join(GOG, "auth.json")
_lock = threading.Lock()

LOGIN = {
    "epic": ("Epic Games", "https://www.epicgames.com/id/login?redirectUrl=https%3A//www.epicgames.com/id/api/redirect"
                           "%3FclientId%3D34a02cf8f4414e29b15921876da36f9a%26responseType%3Dcode"),
    "gog": ("GOG", "https://auth.gog.com/auth?client_id=46899977096215655&redirect_uri=https%3A%2F%2Fembed.gog.com"
                   "%2Fon_login_success%3Forigin%3Dclient&response_type=code&layout=galaxy"),
    "steam": ("Steam", "https://store.steampowered.com/login/?redir=account"),
}
STORES = ("steam", "epic", "gog", "amazon")


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, value):
    path = os.path.join(DATA, name)
    with _lock:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)


def signed(store):
    if store == "steam":
        return bool(load("steam.json", {}).get("user"))
    if store == "epic":
        return bool((load("epic/user.json", {}) or {}).get("refresh_token"))
    if store == "gog":
        return bool(load("gog/auth.json", {}))
    return store == "amazon" and os.path.isfile(os.path.join(AMAZON, "nile", "current_user.json"))


def tool(store, *args, lane=None):
    exe = {"steam": r"depot\DepotDownloader.exe", "epic": "legendary.exe", "gog": "gogdl.exe", "amazon": "nile.exe"}[store]
    env = {"LEGENDARY_CONFIG_PATH": EPIC, "NILE_CONFIG_PATH": AMAZON, **(lane.env(store == "steam") if lane else {})}
    if store == "gog":
        os.makedirs(GOG, exist_ok=True)
        args = ("--auth-config-path", GOG_AUTH, *args)
    return spawn([os.path.join(TOOLS, exe), *args], env=env, creationflags=NO_WINDOW, cwd=DATA if os.path.isdir(DATA) else None,
                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="latin-1" if store == "steam" else "utf-8",
                 errors="replace")


def run(store, *args, timeout=120):
    p = tool(store, *args)
    try:
        return p.communicate(timeout=timeout)[0] or ""
    except subprocess.TimeoutExpired:
        p.kill()
        return ""


# ---- signing in

class SteamQr:
    """DepotDownloader prints a QR code made of blocks; this turns it into rows of 0/1 for the page."""

    def __init__(self):
        self.state, self.rows, self.proc = "idle", [], None

    def start(self):
        self.stop()
        self.state, self.rows = "wait", []
        threading.Thread(target=self._work, daemon=True).start()

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()

    def _work(self):
        out = os.path.join(DATA, "steam-check")
        try:
            os.makedirs(DATA, exist_ok=True)
            p = self.proc = tool("steam", "-app", "1007", "-qr", "-remember-password", "-manifest-only",
                                 "-loginid", str(random.randint(10**6, 2**31)), "-dir", out)
            rows, user = [], None
            for line in p.stdout:
                line = line.rstrip("\r\n")
                if len(line) > 40 and not line.strip(" \xdb"):
                    rows.append([int(c == "\xdb") for c in line[::2]])
                    if len(rows) == len(rows[0]):
                        self.rows, self.state, rows = rows, "scan", []
                else:
                    rows = []
                m = re.search(r"-username (\S+) -remember-password", line)
                if m:
                    user, self.state = m.group(1), "scanned"
            p.wait()
            if self.proc is not p:
                return
            if user:
                save("steam.json", {**load("steam.json", {}), "user": user})
            self.state = "done" if user else "error"
        except OSError:
            self.state = "error"
        finally:
            shutil.rmtree(out, ignore_errors=True)


def login_page(store):
    """(window title, address, function that picks the one-time code out of the final page, finish step)"""
    if store == "amazon":
        d = json.loads(run("amazon", "auth", "--login", "--non-interactive").strip().splitlines()[-1])

        def pick(url, win):
            return urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("openid.oa2.authorization_code", [None])[0]
        return "Amazon Games", d["url"], pick, lambda code: run(
            "amazon", "register", "--code", code, "--client-id", d["client_id"], "--code-verifier", d["code_verifier"],
            "--serial", d["serial"])

    def pick(url, win):
        if store == "gog" and url.startswith("https://embed.gog.com/on_login_success"):
            return urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("code", [None])[0]
        if store == "epic" and url.startswith("https://www.epicgames.com/id/api/redirect"):
            return json.loads(win.evaluate_js("document.body.innerText") or "{}").get("authorizationCode")
    return *LOGIN[store], pick, lambda code: run(store, "auth", "--code", code)


# Runs inside Steam's own signed-in page. The session stays there; only the list of games comes back.
STEAM_LIBRARY_JS = """
(async () => {
  const c = await (await fetch('/pointssummary/ajaxgetasyncconfig', {credentials: 'include'})).json();
  const t = c && c.data && c.data.webapi_token;
  if (!t) return null;
  const id = JSON.parse(atob(t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).sub;
  const r = await (await fetch('https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?include_appinfo=1&include_played_free_games=1&steamid='
    + id + '&access_token=' + encodeURIComponent(t))).json();
  return (r.response.games || []).map(g => ({id: g.appid, title: g.name, minutes: g.playtime_forever || 0, last: g.rtime_last_played || 0}));
})()"""


def logout(store):
    if store == "steam":
        save("steam.json", {})
        save("steam_games.json", [])
    elif store == "epic":
        run("epic", "auth", "--delete")
    elif store == "gog":
        save("gog/auth.json", {})
    elif store == "amazon":
        run("amazon", "auth", "--logout")


# ---- libraries

def get(url, token=None):
    req = urllib.request.Request(url, headers={"User-Agent": "GameHub", **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def gog_details(ids):
    titles = {}
    for i in range(0, len(ids), 40):
        for p in get("https://api.gog.com/products?ids=" + ",".join(map(str, ids[i:i + 40]))):
            if p.get("game_type", "game") == "game" and (p.get("content_system_compatibility") or {}).get("windows", True):
                titles[p["id"]] = p["title"]

    def art(gid):
        try:
            links = get(f"https://api.gog.com/v2/games/{gid}")["_links"]
            return [(links.get(k) or {}).get("href", "") for k in ("boxArtImage", "backgroundImage")]
        except (OSError, ValueError, KeyError):
            return ["", ""]
    with ThreadPoolExecutor(8) as ex:
        pics = list(ex.map(art, titles))
    return [{"id": g, "title": t, "cover": c, "hero": h} for (g, t), (c, h) in zip(titles.items(), pics)]


def sync(store):
    """Refresh the saved list of games that belong to the account."""
    if not signed(store):
        return
    if store == "epic":
        run("epic", "list", "--json", timeout=300)          # fills epic/metadata
    elif store == "amazon":
        run("amazon", "library", "sync", timeout=300)       # fills amazon/nile/library.json
    elif store == "gog":
        cred = json.loads(run("gog", "auth").strip().splitlines()[-1])
        save("gog/games.json", gog_details(get("https://embed.gog.com/user/data/games", cred["access_token"])["owned"]))


# ---- downloading

def folder_name(title):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", title).strip(" .") or "game"


def home(store, title):
    """The folder a download gets; nothing else is ever kept in it."""
    return os.path.join(GAMES, store.capitalize(), folder_name(title))


def download(store, gid, title, lane):
    """Starts the download and returns its process."""
    d = home(store, title)
    os.makedirs(os.path.dirname(d), exist_ok=True)
    if store == "steam":
        return tool("steam", "-app", str(int(gid)), "-username", load("steam.json", {})["user"], "-remember-password",
                    "-os", "windows", "-max-downloads", "40", "-loginid", str(random.randint(10**6, 2**31)), "-dir", d, lane=lane)
    if store == "epic":
        return tool("epic", "-y", "install", gid, "--base-path", os.path.dirname(d), "--game-folder", os.path.basename(d),
                    "--skip-sdl", "--skip-dlcs", lane=lane)
    if store == "gog":                           # makes its own folder inside
        return tool("gog", "download", str(gid), "--platform", "windows", "--path", d, "--lang", "en-US", "--skip-dlcs", lane=lane)
    return tool("amazon", "install", gid, "--path", d, lane=lane)


def depot_sizes(d):
    """Size of every package of a Steam game, from the manifests DepotDownloader keeps beside the download."""
    out = {}
    for f in sorted(glob.glob(os.path.join(glob.escape(d), ".DepotDownloader", "*.manifest")), key=os.path.getmtime):
        with open(f, "rb") as h:
            b = h.read()
        i = 0
        while i + 8 <= len(b):                   # sections: kind, length, content
            kind, n = struct.unpack_from("<II", b, i)
            i += 8
            if kind == 0x1F4812BE:               # metadata: numbered values, 5 = bytes on disk
                val, shift, nums = 0, 0, []
                for c in b[i:i + n]:
                    val, shift = val | (c & 127) << shift, shift + 7
                    if c < 128:
                        nums.append(val)
                        val = shift = 0
                out[os.path.basename(f).split("_")[0]] = dict(zip([k >> 3 for k in nums[::2]], nums[1::2])).get(5, 0)
            i += n
    return out


def find_dir(store, gid, title):
    d = home(store, title)
    if store == "gog":
        hits = glob.glob(os.path.join(glob.escape(d), "**", f"goggame-{gid}.info"), recursive=True)
        return os.path.dirname(hits[0]) if hits else ""
    if store == "epic":
        return (load("epic/installed.json", {}).get(gid) or {}).get("install_path", "")
    return d if os.path.isdir(d) else ""


def wipe(d):
    """Deletes the whole folder of one game, and only inside GameHub's own games folder."""
    d, root = os.path.realpath(d), os.path.realpath(GAMES)
    part = os.path.relpath(d, root).split(os.sep) if os.path.splitdrive(d)[0].lower() == os.path.splitdrive(root)[0].lower() else []
    if len(part) < 2 or part[0] not in [s.capitalize() for s in STORES]:
        return False
    top = os.path.join(root, part[0], part[1])
    for _ in range(10):                          # the stopped tool may still hold a file for a moment
        shutil.rmtree(top, ignore_errors=True)
        if not os.path.isdir(top):
            return True
        time.sleep(0.5)
    return False


def size_of(d):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs if os.path.isfile(os.path.join(r, f)))


def remember(uid, d, title):
    own = load("installed.json", {})
    own[uid] = {"dir": d, "title": title, "size": size_of(d), "at": int(time.time())}
    save("installed.json", own)


def remove(uid):
    """Deletes a game GameHub downloaded. Only ever a folder directly inside GameHub's own games folder."""
    own = load("installed.json", {})
    rec = own.get(uid)
    if not rec:
        return False
    store, gid = uid.split(":", 1)
    if store in ("epic", "amazon"):
        run(store, *(["-y"] if store == "epic" else []), "uninstall", gid, timeout=300)
    if os.path.isdir(rec["dir"]) and not wipe(rec["dir"]):
        return False
    own.pop(uid)
    save("installed.json", own)
    return True


# ---- running

SKIP = re.compile(r"crash|unins|setup|redist|vcredist|dxsetup|prereq|helper|report|dotnet|easyanticheat|_be\b|battleye|cef|webview", re.I)


def game_exe(d, title, launch):
    """The program Steam itself starts when known, otherwise the most likely one in the folder."""
    full = os.path.normpath(os.path.join(d, launch)) if launch else ""
    if full.startswith(d + os.sep) and os.path.isfile(full):
        return full
    key, best = re.sub(r"\W", "", title.lower()), None
    for root, dirs, files in os.walk(d):
        depth = root[len(d):].count(os.sep)
        dirs[:] = [x for x in dirs if not x.startswith((".", "_CommonRedist"))] if depth < 4 else []
        for f in files:
            if f.lower().endswith(".exe") and not SKIP.search(f):
                p, name = os.path.join(root, f), re.sub(r"\W", "", f[:-4].lower())
                rank = (name in key or key in name, -depth, os.path.getsize(p))
                if best is None or rank > best[0]:
                    best = (rank, p)
    return best[1] if best else None


def play_steam(gid, rec, launch, args):
    exe = game_exe(rec["dir"], rec["title"], launch)
    if not exe:
        return {"ok": False, "error": "no program found"}
    needs = any(f.lower().startswith("steam_api") and f.lower().endswith(".dll") for _, _, fs in os.walk(rec["dir"]) for f in fs)
    client, started = Steam().client(), False
    if needs and not client:
        return {"ok": False, "need": "steamclient"}
    if needs and not steam_direct.ready():               # the real Steam, without its window
        started = not steam_direct.running()
        if started:
            spawn([client, "-silent"], cwd=os.path.dirname(client))
        end = time.time() + 60
        while not steam_direct.ready():
            if time.time() > end:
                return {"ok": False, "need": "steamlogin"}
            time.sleep(0.5)
    p = spawn([exe, *args], cwd=os.path.dirname(exe), env={"SteamAppId": str(gid), "SteamGameId": str(gid)})

    def after():
        p.wait()
        time.sleep(5)
        if not steam_direct.playing() and not Steam().downloads():
            spawn([client, "-shutdown"])
    if started:
        threading.Thread(target=after, daemon=True).start()
    return {"ok": True, "here": True}


def play(uid, launch="", args=()):
    rec = load("installed.json", {}).get(uid)
    store, gid = uid.split(":", 1)
    if store == "steam":
        return play_steam(gid, rec, launch, list(args))
    p = tool(store, "launch", gid) if store != "gog" else tool("gog", "launch", rec["dir"], gid, "--platform", "windows")
    threading.Thread(target=p.communicate, daemon=True).start()
    return {"ok": True, "here": True}
