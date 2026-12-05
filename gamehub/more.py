"""Smaller launchers, plus games the user adds by hand."""
import configparser
import glob
import os
import re
import sqlite3

from .paths import DATA
from .providers import HKCU, HKLM, LOCAL, Provider, protocol_exe, read_json, reg, subkeys

ROAMING = os.environ.get("APPDATA", "")


def rows(path, sql):
    """Read-only query on another program's database; [] when it is missing or different."""
    if not os.path.isfile(path):
        return []
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []


class Rockstar(Provider):
    id, name, site = "rockstar", "Rockstar Games", "https://socialclub.rockstargames.com/rockstar-games-launcher"
    package, can_install = "RockstarGames.Launcher", False
    ROOT = r"SOFTWARE\Rockstar Games"

    def client(self):
        exe = os.path.join(reg(HKLM, self.ROOT + r"\Launcher", "InstallFolder") or "", "Launcher.exe")
        return exe if os.path.isfile(exe) else None

    def games(self):
        out = []
        for k in subkeys(HKLM, self.ROOT):
            d = reg(HKLM, rf"{self.ROOT}\{k}", "InstallFolder")
            if d and os.path.isdir(d) and k not in ("Launcher", "Rockstar Games Social Club"):
                out.append(self.game(k, k, True, dir=d))
        return out

    def command(self, g, act):
        return [self.client(), "-launchTitleInFolder", g["dir"]] if act == "play" else [self.client()]


class Roblox(Provider):
    id, name, site, package = "roblox", "Roblox", "https://www.roblox.com/download", "Roblox.Roblox"
    can_install = False

    def client(self):
        return protocol_exe("roblox-player")

    def games(self):
        return [self.game("player", "Roblox", True, dir=os.path.dirname(self.client() or ""))]

    def command(self, g, act):
        return {"play": [self.client()], "uninstall": "ms-settings:appsfeatures"}.get(act, "https://www.roblox.com/charts")


class Prism(Provider):
    id, name, site = "prism", "Prism Launcher", "https://prismlauncher.org/download/windows/"
    package, can_install = "PrismLauncher.PrismLauncher", False
    ROOT = os.path.join(ROAMING, "PrismLauncher", "instances")

    def client(self):
        return protocol_exe("prismlauncher")

    def games(self):
        out = [self.game("app", "Minecraft (Prism)", True)]
        for cfg in glob.glob(os.path.join(glob.escape(self.ROOT), "*", "instance.cfg")):
            folder = os.path.dirname(cfg)
            c = configparser.RawConfigParser(strict=False)
            try:
                with open(cfg, encoding="utf-8") as f:
                    text = f.read()
                c.read_string(text if text.lstrip().startswith("[") else "[General]\n" + text)
                title = c.get("General", "name", fallback="") or os.path.basename(folder)
            except (OSError, configparser.Error):
                title = os.path.basename(folder)
            out.append(self.game(os.path.basename(folder), title, True, dir=folder))
        return out

    def watch(self):
        return [self.ROOT]

    def command(self, g, act):
        return [self.client()] + (["--launch", g["gid"]] if act == "play" and g["gid"] != "app" else [])


class Modrinth(Provider):
    id, name, site = "modrinth", "Modrinth", "https://modrinth.com/app"
    package, can_install = "Modrinth.ModrinthApp", False

    def client(self):
        exe = os.path.join((reg(HKCU, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Modrinth App",
                                "InstallLocation") or "").strip('"'), "Modrinth App.exe")
        return exe if os.path.isfile(exe) else None

    def games(self):
        return [self.game("app", "Minecraft (Modrinth)", True, dir=os.path.join(ROAMING, "ModrinthApp", "profiles"))]

    def command(self, g, act):
        return [self.client()]


class Itch(Provider):
    id, name, site, package = "itch", "itch.io", "https://itch.io/app", "ItchIo.Itch"
    DB = os.path.join(ROAMING, "itch", "db", "butler.db")

    def client(self):
        return protocol_exe("itch")

    def games(self):
        inst = {r[0]: r[1] for r in rows(self.DB, "SELECT game_id, id FROM caves")}
        return [self.game(gid, title, gid in inst, cave=inst.get(gid), covers=[c] if c else [])
                for gid, title, c in rows(self.DB, "SELECT id, title, cover_url FROM games WHERE id IN "
                                          "(SELECT game_id FROM caves UNION SELECT game_id FROM download_keys)")]

    def watch(self):
        return [self.DB]

    def command(self, g, act):
        if act == "play":
            return f"itch://caves/{g['cave']}/launch"
        return f"itch://install?game_id={g['gid']}" if act == "install" else f"itch://games/{g['gid']}"


class Amazon(Provider):
    id, name, site, package = "amazon", "Amazon Games", "https://gaming.amazon.com/amazon-games-app", "Amazon.Games"
    ROOT = os.path.join(LOCAL, "Amazon Games", "Data", "Games", "Sql")

    def client(self):
        return protocol_exe("amazon-games")

    def games(self):
        inst = {r[0]: r for r in rows(os.path.join(self.ROOT, "GameInstallInfo.sqlite"),
                                      "SELECT Id, ProductTitle, InstallDirectory FROM DbSet WHERE Installed = 1")}
        owned = {r[0]: r for r in rows(os.path.join(self.ROOT, "GameProductInfo.sqlite"),
                                       "SELECT ProductIdStr, ProductTitle, ProductIconUrl FROM DbSet")}
        for x in read_json(os.path.join(DATA, "amazon", "nile", "library.json"), []) or []:
            p = x.get("product") or {}
            if p.get("id"):
                owned.setdefault(p["id"], (p["id"], p.get("title") or "?", (p.get("productDetail") or {}).get("iconUrl")))
        return [self.game(i, (owned.get(i) or inst.get(i))[1], i in inst, dir=inst[i][2] if i in inst else "", direct=True,
                          covers=[owned[i][2]] if i in owned and owned[i][2] else [])
                for i in set(inst) | set(owned) if re.fullmatch(r"[\w.-]+", str(i))]

    def watch(self):
        return [os.path.join(self.ROOT, "GameInstallInfo.sqlite"), os.path.join(DATA, "amazon", "nile", "library.json")]

    def command(self, g, act):
        return f"amazon-games://play/{g['gid']}" if act in ("play", "install") else [self.client()]


MORE = [Rockstar(), Roblox(), Prism(), Modrinth(), Itch(), Amazon()]
