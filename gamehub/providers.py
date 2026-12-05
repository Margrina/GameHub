"""One class per game launcher. Each finds its client, lists the games, and returns the
official link (or command) that makes that client install / run / remove a game.
No passwords or login tokens are read: the launcher itself stays signed in and does the work."""
import base64
import glob
import json
import os
import re
import sqlite3
import winreg
import xml.etree.ElementTree as ET

from . import formats as F
from .paths import DATA as MINE, HERE

HKLM, HKCU, HKCR = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER, winreg.HKEY_CLASSES_ROOT
PROGRAMDATA = os.environ.get("ProgramData", r"C:\ProgramData")
LOCAL = os.environ.get("LOCALAPPDATA", "")


def reg(root, path, name=""):
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
                v = winreg.QueryValueEx(k, name)[0]
                if v not in (None, ""):
                    return v
        except OSError:
            pass
    return None


def subkeys(root, path, view=winreg.KEY_WOW64_32KEY):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
            return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return []


def protocol_exe(proto):
    cmd = reg(HKCR, proto + r"\shell\open\command") or ""
    m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd)
    path = (m.group(1) or m.group(2)) if m else ""
    return path if path and os.path.isfile(path) else None


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def norm(title):
    t = re.sub(r"\(.*?\)|[®™©]", "", title.lower()).replace("_", " ")
    return re.sub(r"[^\w]+", "", t)


class Provider:
    id = name = site = ""
    package = ""                # its name in winget, for installing the launcher itself
    can_install = True          # False: the client has no "install this game" link

    def client(self):           # path of the launcher, None when it is not on this PC
        return None

    def games(self):
        return []

    def watch(self):            # files whose change means the library changed
        return []

    def downloads(self):
        return {}

    def command(self, game, act):
        return None

    def game(self, gid, title, installed=False, **kw):
        return {"uid": f"{self.id}:{gid}", "gid": str(gid), "source": self.id, "title": title,
                "installed": installed, "dir": "", "size": 0, "minutes": 0, "last": 0,
                "covers": [], "hero": [], "progress": None, "direct": False, "can_install": self.can_install, **kw}


class Steam(Provider):
    id, name, site = "steam", "Steam", "https://store.steampowered.com/about/"
    package = "Valve.Steam"
    HIDDEN = {228980, 480, 250820}
    CDN = "https://shared.steamstatic.com/store_item_assets/steam/apps"

    def root(self):
        p = reg(HKCU, r"Software\Valve\Steam", "SteamPath") or reg(HKLM, r"SOFTWARE\Valve\Steam", "InstallPath")
        return os.path.normpath(p) if p else None

    def client(self):
        exe = os.path.join(self.root() or "", "steam.exe")
        return exe if os.path.isfile(exe) else None

    def libraries(self):
        root = self.root()
        if not self.client():
            return []
        libs = [root]
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
                for v in (F.ci(F.text_vdf(f.read()), "libraryfolders") or {}).values():
                    if isinstance(v, dict) and v.get("path"):
                        libs.append(os.path.normpath(v["path"]))
        except (OSError, TypeError):
            pass
        return list({os.path.normcase(p): p for p in libs if p}.values())

    def manifests(self):
        out = {}
        for lib in self.libraries():
            for f in glob.glob(os.path.join(glob.escape(lib), "steamapps", "appmanifest_*.acf")):
                try:
                    with open(f, encoding="utf-8", errors="replace") as h:
                        d = F.ci(F.text_vdf(h.read()), "AppState") or {}
                    out[int(F.ci(d, "appid"))] = (d, lib)
                except (OSError, TypeError, ValueError):
                    continue
        return out

    @staticmethod
    def _int(d, k):
        try:
            return int(F.ci(d, k) or 0)
        except (TypeError, ValueError):
            return 0

    def _progress(self, d):
        if self._int(d, "StateFlags") & 4:
            return None
        total = self._int(d, "BytesToDownload")
        return round(100 * self._int(d, "BytesDownloaded") / total, 1) if total else 0

    def downloads(self):
        out = {}
        for appid, (d, _) in self.manifests().items():
            pct = self._progress(d)
            if pct is not None:
                out[f"steam:{appid}"] = pct
        return out

    def stats(self):
        files = glob.glob(os.path.join(glob.escape(self.root()), "userdata", "*", "config", "localconfig.vdf"))
        if not files:
            return {}
        with open(max(files, key=os.path.getmtime), encoding="utf-8", errors="replace") as f:
            return F.ci(F.text_vdf(f.read()), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps") or {}

    def art(self, appid, info):
        assets = F.ci(info, "library_assets_full") or {}

        def remote(kind):
            img = F.ci(assets, kind, "image")
            path = (img.get("english") or next(iter(img.values()), "")) if isinstance(img, dict) else ""
            return [f"{self.CDN}/{appid}/{path}"] if path else []

        cover = [f"/img/steam/{appid}/library_600x900.jpg"] + remote("library_capsule") + \
                [f"{self.CDN}/{appid}/library_600x900.jpg"]
        hero = [f"/img/steam/{appid}/library_hero.jpg"] + remote("library_hero") + \
               [f"{self.CDN}/{appid}/library_hero.jpg"]
        return cover, hero

    def local_art(self, appid, name):
        base = os.path.join(self.root() or "", "appcache", "librarycache", str(int(appid)))
        hits = glob.glob(os.path.join(base, name)) or glob.glob(os.path.join(base, "*", name))
        return hits[0] if hits else None

    @staticmethod
    def start(info):
        """Program and arguments Steam uses on Windows, from the game's own settings."""
        for e in (F.ci(info, "launch") or {}).values():
            if isinstance(e, dict) and "windows" in str(F.ci(e, "config", "oslist") or "windows") and \
                    str(F.ci(e, "type") or "default") in ("default", "none", "option1"):
                return F.ci(e, "executable") or "", str(F.ci(e, "arguments") or "").split()
        return "", []

    def games(self):
        out = self.local_games() if self.client() else []
        have = {g["gid"] for g in out}
        for x in read_json(os.path.join(MINE, "steam_games.json"), []):     # the account's list, when Steam is not here
            if str(x["id"]) not in have and x["id"] not in self.HIDDEN:
                cover, hero = self.art(x["id"], {})
                out.append(self.game(x["id"], x["title"], covers=cover + [f"{self.CDN}/{x['id']}/header.jpg"], hero=hero,
                                     minutes=x["minutes"], last=x["last"], direct=True))
        return out

    def local_games(self):
        cache = os.path.join(self.root(), "appcache")
        try:
            info = F.steam_appinfo(os.path.join(cache, "appinfo.vdf"))
        except Exception:
            info = {}
        try:
            owned = F.steam_package_apps(os.path.join(cache, "packageinfo.vdf"))
        except Exception:
            owned = set()
        stats, man, out = self.stats(), self.manifests(), []
        for appid in (set(man) | owned) - self.HIDDEN:
            c = info.get(appid, {})
            kind = str(F.ci(c, "type") or "").lower()
            d, lib = man.get(appid, ({}, ""))
            if kind not in (("game", "application", "demo", "beta", "") if d else ("game",)):
                continue
            title = F.ci(d, "name") or F.ci(c, "name")
            if not title or title.startswith(("Proton ", "Steam Linux Runtime")):
                continue
            cover, hero = self.art(appid, c)
            st = stats.get(str(appid)) or {}
            progress = self._progress(d) if d else None
            out.append(self.game(
                appid, title, bool(d) and progress is None, progress=progress, covers=cover, hero=hero,
                dir=os.path.join(lib, "steamapps", "common", F.ci(d, "installdir") or "") if d else "",
                tool=kind == "application", launch=self.start(c), direct=True,
                size=self._int(d, "SizeOnDisk"), minutes=self._int(st, "Playtime"), last=self._int(st, "LastPlayed")))
        return out

    def watch(self):
        return [os.path.join(p, "steamapps") for p in self.libraries()] + \
               [os.path.join(self.root() or "", "appcache", "packageinfo.vdf"), os.path.join(MINE, "steam_games.json")]

    def command(self, g, act):
        verb = {"play": "rungameid", "install": "install", "uninstall": "uninstall", "store": "store"}.get(act)
        return f"steam://{verb}/{g['gid']}" if verb else None


class Epic(Provider):
    id, name, site = "epic", "Epic Games", "https://store.epicgames.com/download"
    package = "EpicGames.EpicGamesLauncher"
    META = os.path.join(MINE, "epic", "metadata")       # the account's own list
    DATA = os.path.join(PROGRAMDATA, "Epic", "EpicGamesLauncher", "Data")
    INSTALLED = os.path.join(PROGRAMDATA, "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat")

    def client(self):
        return protocol_exe("com.epicgames.launcher")

    def installed(self):
        out = {}
        for x in (read_json(self.INSTALLED, {}) or {}).get("InstallationList", []):
            if os.path.isdir(x.get("InstallLocation", "")):
                out[x["AppName"]] = {"dir": x["InstallLocation"], "size": 0}
        for f in glob.glob(os.path.join(self.DATA, "Manifests", "*.item")):
            m = read_json(f)
            if m and m.get("AppName"):
                if m.get("bIsIncompleteInstall"):
                    out.pop(m["AppName"], None)
                else:
                    out[m["AppName"]] = {"dir": m.get("InstallLocation", ""), "size": m.get("InstallSize", 0)}
        return out

    def games(self):
        try:
            with open(os.path.join(self.DATA, "Catalog", "catcache.bin"), "rb") as f:
                catalog = json.loads(base64.b64decode(f.read()))
        except (OSError, ValueError):
            catalog = []
        seen = {x.get("id") for x in catalog}
        for f in glob.glob(os.path.join(self.META, "*.json")):
            x = (read_json(f, {}) or {}).get("metadata") or {}
            if x.get("id") and x.get("title") and x["id"] not in seen:
                catalog.append(x)
        inst, out = self.installed(), []
        for x in catalog:
            cats = {c.get("path") for c in x.get("categories", [])}
            rel = next((r for r in x.get("releaseInfo", [])
                        if r.get("appId") and "Windows" in (r.get("platform") or ["Windows"])), None)
            if "games" not in cats or cats & {"addons", "hidden"} or not rel or (x.get("mainGameItem") or {}).get("id"):
                continue
            art = {i.get("type"): i.get("url") for i in x.get("keyImages", [])}
            app = rel["appId"]
            managed = {"ThirdPartyManagedApp", "ThirdPartyManagedProvider"} & set(x.get("customAttributes") or {})
            out.append(self.game(
                app, x["title"], app in inst, ref=f"{x['namespace']}%3A{x['id']}%3A{app}", direct=not managed,
                covers=[art["DieselGameBoxTall"] + "?h=600&quality=medium&resize=1&w=450"] if art.get("DieselGameBoxTall") else [],
                hero=[art["DieselGameBox"] + "?h=600&quality=medium&resize=1&w=1200"] if art.get("DieselGameBox") else [],
                **inst.get(app, {})))
        return out

    def watch(self):
        return [self.META, self.INSTALLED, os.path.join(self.DATA, "Manifests"), os.path.join(self.DATA, "Catalog", "catcache.bin")]

    def command(self, g, act):
        base = "com.epicgames.launcher://"
        return {"play": f"{base}apps/{g['ref']}?action=launch&silent=true",
                "install": f"{base}apps/{g['ref']}?action=install",
                "uninstall": base + "store/library", "store": base + "store/library"}.get(act)


class Ubisoft(Provider):
    id, name, site = "ubisoft", "Ubisoft Connect", "https://www.ubisoft.com/ubisoft-connect/download"
    package = "Ubisoft.Connect"
    CACHE = os.path.join(LOCAL, "Ubisoft Game Launcher", "cache", "ownership")

    def client(self):
        d = reg(HKLM, r"SOFTWARE\Ubisoft\Launcher", "InstallDir") or ""
        return next((p for n in ("UbisoftConnect.exe", "upc.exe")
                     if os.path.isfile(p := os.path.join(d, n))), None)

    def owned(self):
        """Only the product numbers are taken; activation keys in the same file are never kept."""
        ids = set()
        for f in glob.glob(os.path.join(self.CACHE, "*")):
            if f.endswith(".vdat"):
                continue
            try:
                with open(f, "rb") as h:
                    body = h.read()[0x108:]
                for n, v in F.protobuf(body):
                    if n == 1 and isinstance(v, bytes):
                        ids.update(x for k, x in F.protobuf(v) if k == 1 and isinstance(x, int))
            except (OSError, ValueError, IndexError):
                continue
        return ids

    def games(self):
        names = read_json(os.path.join(HERE, "ubisoft_games.json"), {})
        inst = {}
        for k in subkeys(HKLM, r"SOFTWARE\Ubisoft\Launcher\Installs"):
            d = reg(HKLM, rf"SOFTWARE\Ubisoft\Launcher\Installs\{k}", "InstallDir")
            if d and os.path.isdir(d):
                inst[k] = os.path.normpath(d)
        out = []
        for gid in {str(i) for i in self.owned() if str(i) in names} | set(inst):
            title = names.get(gid) or os.path.basename(inst[gid])
            out.append(self.game(gid, re.sub(r"\s*\(Steam.*?\)", "", title), gid in inst, dir=inst.get(gid, ""),
                                 steam_edition="(Steam" in title))
        return out

    def watch(self):
        return [self.CACHE]

    def command(self, g, act):
        return {"play": f"uplay://launch/{g['gid']}/0", "install": f"uplay://install/{g['gid']}",
                "uninstall": f"uplay://uninstall/{g['gid']}"}.get(act)


class Gog(Provider):
    id, name, site = "gog", "GOG Galaxy", "https://www.gog.com/galaxy"
    package = "GOG.Galaxy"
    DB = os.path.join(PROGRAMDATA, "GOG.com", "Galaxy", "storage", "galaxy-2.0.db")

    def client(self):
        d = reg(HKLM, r"SOFTWARE\GOG.com\GalaxyClient\paths", "client") or ""
        exe = os.path.join(d, "GalaxyClient.exe")
        return exe if os.path.isfile(exe) else None

    def games(self):
        found = {}
        try:
            db = sqlite3.connect(f"file:{self.DB}?mode=ro", uri=True, timeout=2)
            try:
                for key, kind, val in db.execute(
                        "SELECT p.releaseKey, t.type, p.value FROM GamePieces p JOIN GamePieceTypes t "
                        "ON t.id = p.gamePieceTypeId JOIN LibraryReleases l ON l.releaseKey = p.releaseKey "
                        "WHERE p.releaseKey LIKE 'gog\\_%' ESCAPE '\\' AND t.type IN ('title', 'originalImages')"):
                    found.setdefault(key[4:], {})[kind] = json.loads(val or "{}")
            finally:
                db.close()
        except (sqlite3.Error, ValueError):
            pass
        for x in read_json(os.path.join(MINE, "gog", "games.json"), []):
            found.setdefault(str(x["id"]), {"title": {"title": x["title"]},
                                            "originalImages": {"verticalCover": x["cover"], "background": x["hero"]}})
        base = r"SOFTWARE\GOG.com\Games"
        inst = {k: reg(HKLM, rf"{base}\{k}", "path") or "" for k in subkeys(HKLM, base)}
        out = []
        for gid in set(found) | set(inst):
            p = found.get(gid, {})
            title = (p.get("title") or {}).get("title") or reg(HKLM, rf"{base}\{gid}", "gameName")
            img = p.get("originalImages") or {}
            if title:
                out.append(self.game(gid, title, gid in inst, dir=inst.get(gid, ""), direct=True,
                                     covers=[u for u in (img.get("verticalCover"),) if u],
                                     hero=[u for u in (img.get("background"),) if u]))
        return out

    def watch(self):
        return [self.DB, os.path.join(MINE, "gog", "games.json")]

    def command(self, g, act):
        if act == "play":
            return [self.client(), "/command=runGame", f"/gameId={g['gid']}", f"/path={g['dir']}"]
        return f"goggalaxy://openGameView/{g['gid']}"


class Ea(Provider):
    id, name, site = "ea", "EA app", "https://www.ea.com/ea-app"
    package = "ElectronicArts.EADesktop"
    can_install = False

    def client(self):
        for name in ("LauncherAppPath", "ClientPath"):
            exe = reg(HKLM, r"SOFTWARE\Electronic Arts\EA Desktop", name)
            if exe and os.path.isfile(exe):
                return exe
        return None

    def games(self):
        out = []
        for root in (r"SOFTWARE\EA Games", r"SOFTWARE\Electronic Arts"):
            for k in subkeys(HKLM, root):
                d = reg(HKLM, rf"{root}\{k}", "Install Dir")
                xml = os.path.join(d or "", "__Installer", "installerdata.xml")
                if not d or not os.path.isfile(xml):
                    continue
                try:
                    cid = next((e.text for e in ET.parse(xml).iter() if e.tag.lower() == "contentid" and e.text), None)
                except (OSError, ET.ParseError):
                    continue
                if cid and re.fullmatch(r"[\w.:@-]+", cid):
                    out.append(self.game(cid, reg(HKLM, rf"{root}\{k}", "DisplayName") or k, True, dir=d))
        return out

    def command(self, g, act):
        return f"origin2://game/launch?offerIds={g['gid']}" if act == "play" else [self.client()]


class BattleNet(Provider):
    id, name, site = "battlenet", "Battle.net", "https://download.battle.net/"
    package = "Blizzard.BattleNet"
    # uid: (launch code, title, free to play)
    PRODUCTS = {"prometheus": ("Pro", "Overwatch 2", 1), "hs_beta": ("WTCG", "Hearthstone", 1),
                "heroes": ("Hero", "Heroes of the Storm", 1), "s2": ("S2", "StarCraft II", 1),
                "wow": ("WoW", "World of Warcraft", 0), "fenris": ("Fen", "Diablo IV", 0),
                "osi": ("OSI", "Diablo II: Resurrected", 0), "diablo3": ("D3", "Diablo III", 0),
                "w3": ("W3", "Warcraft III: Reforged", 0), "s1": ("S1", "StarCraft", 0),
                "auks": ("AUKS", "Call of Duty", 0)}

    def client(self):
        d = reg(HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Battle.net", "InstallLocation") or ""
        exe = os.path.join(d, "Battle.net.exe")
        return exe if d and os.path.isfile(exe) else None

    def games(self):
        base, inst = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", {}
        for k in subkeys(HKLM, base):
            m = re.search(r"Battle\.net.*--uid=(\S+)", reg(HKLM, rf"{base}\{k}", "UninstallString") or "")
            if m:
                inst[m.group(1)] = reg(HKLM, rf"{base}\{k}", "InstallLocation") or ""
        return [self.game(u, t, u in inst, dir=inst.get(u, ""))
                for u, (_, t, free) in self.PRODUCTS.items() if free or u in inst]

    def command(self, g, act):
        if act == "play":
            return [self.client(), f"--exec=launch {self.PRODUCTS[g['gid']][0]}"]
        return [self.client(), f"--game={g['gid']}"]


class Riot(Provider):
    id, name, site = "riot", "Riot Games", "https://www.riotgames.com/"
    PRODUCTS = {"valorant": "VALORANT", "league_of_legends": "League of Legends", "bacon": "Legends of Runeterra"}
    META = os.path.join(PROGRAMDATA, "Riot Games")

    def client(self):
        d = read_json(os.path.join(self.META, "RiotClientInstalls.json"), {}) or {}
        return next((p for k in ("rc_default", "rc_live") if (p := d.get(k)) and os.path.isfile(p)), None)

    def games(self):
        return [self.game(p, t, os.path.isdir(os.path.join(self.META, "Metadata", p + ".live")))
                for p, t in self.PRODUCTS.items()]

    def watch(self):
        return [os.path.join(self.META, "Metadata")]

    def command(self, g, act):
        if act in ("play", "install"):
            return [self.client(), f"--launch-product={g['gid']}", "--launch-patchline=live"]
        return [self.client()]


class Xbox(Provider):
    id, name, site = "xbox", "Xbox", "https://www.xbox.com/apps/xbox-app-for-pc"
    can_install = False
    REPO = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"

    def _packages(self):
        return subkeys(HKCU, self.REPO, winreg.KEY_WOW64_64KEY)

    def client(self):
        return "msxbox:" if any(k.startswith("Microsoft.GamingApp_") for k in self._packages()) else None

    def games(self):
        out = []
        for full in self._packages():
            root = reg(HKCU, rf"{self.REPO}\{full}", "PackageRootFolder") or ""
            cfg = os.path.join(root, "MicrosoftGame.config")
            if not root or not os.path.isfile(cfg):
                continue
            try:
                vis = next((e for e in ET.parse(cfg).iter() if e.tag.endswith("ShellVisuals")), None)
                app = next(e.get("Id") for e in ET.parse(os.path.join(root, "AppxManifest.xml")).iter()
                           if e.tag.endswith("}Application"))
            except (OSError, ET.ParseError, StopIteration):
                continue
            part = full.split("_")
            family = f"{part[0]}_{part[-1]}"
            vis = vis.attrib if vis is not None else {}
            title = vis.get("DefaultDisplayName") or part[0]
            logo = next((p for k in ("Square480x480Logo", "Square150x150Logo")
                         if vis.get(k) and os.path.isfile(p := os.path.join(root, vis[k]))), "")
            out.append(self.game(family, title, True, aumid=f"{family}!{app}", dir=root, logo=logo,
                                 covers=[f"/img/xbox/{family}/logo"] if logo else []))
        return out

    def command(self, g, act):
        return {"play": f"shell:AppsFolder\\{g['aumid']}", "uninstall": "ms-settings:appsfeatures",
                "store": f"ms-windows-store://pdp/?PFN={g['gid']}"}.get(act)


ALL = [Steam(), Epic(), Ubisoft(), Xbox(), Gog(), Ea(), BattleNet(), Riot()]
