# GameHub

One launcher for all your games, in Hebrew. Sign in to your store accounts inside GameHub and download games straight to `C:\Games`, without installing Steam, Epic Games, GOG or Amazon Games.

משגר אחד לכל המשחקים. מתחברים לחשבונות בתוך GameHub ומורידים משחקים ישר למחשב, בלי להתקין את הלאנצ'רים עצמם.

## What it does

- **One library** for Steam, Epic Games, GOG, Amazon Games, Ubisoft Connect, EA app, Battle.net, Riot, Rockstar, Xbox, Roblox, Prism, Modrinth, itch.io, and games you add yourself.
- **Downloads without the launcher** for Steam (QR sign-in from the Steam phone app), Epic, GOG and Amazon. Passwords are typed only on the store's own page.
- **Downloads page** with a live progress wave, a speed graph (network and disk), pause, resume and cancel. Unfinished downloads continue after a restart.
- **Speed control**: an optional overall limit (unlimited by default). When several games download together the speed is shared equally, and each game can be set to get less or more.
- **Two looks**: white with neon cyan, or grey glass. Animations use [Motion](https://motion.dev).

Games from Ubisoft, EA, Battle.net, Riot, Rockstar and Xbox still need their own launcher to run. A Steam game that needs the Steam client starts the official Steam hidden, and Steam closes again after the game.

## Run from source

Windows 10/11, Python 3.12+ and Microsoft Edge WebView2.

```
pip install pywebview psutil pythonnet
python get_tools.py
python GameHub.pyw
```

`get_tools.py` downloads the four download tools from their official GitHub releases and keeps them only if their SHA-256 matches the tested versions:

| Tool | Version | Used for | Licence |
| --- | --- | --- | --- |
| [DepotDownloader](https://github.com/SteamRE/DepotDownloader) | 3.4.0 | Steam | GPL-2.0 |
| [Legendary](https://github.com/derrod/legendary) | 0.21.1 | Epic Games | GPL-3.0 |
| [gogdl](https://github.com/Heroic-Games-Launcher/heroic-gogdl) | 1.4.1 | GOG | GPL-3.0 |
| [Nile](https://github.com/imLinguin/nile) | 1.2.0 | Amazon Games | GPL-3.0 |

## Build the exe

```
pip install pyinstaller
build.bat
```

The result is `dist\GameHub\GameHub.exe`.

## For development

`python GameHub.pyw --dev --dry` serves the interface at http://127.0.0.1:8781/ for a normal browser, with separate settings, and reports launcher commands instead of running them.

Settings and sign-ins are kept in `%LOCALAPPDATA%\GameHub`. Downloaded games go to `C:\Games\<store>\<game>`, and GameHub only ever deletes inside that folder.

## Layout

| Path | What |
| --- | --- |
| `gamehub/providers.py`, `more.py` | Reading each launcher's library |
| `gamehub/accounts.py` | Store sign-in, downloads and running games without the launcher |
| `gamehub/jobs.py` | Download queue: progress, pause, resume, cancel |
| `gamehub/traffic.py` | Local per-download relay that measures, limits and shares speed |
| `gamehub/api.py` | Everything the page can call |
| `gamehub/ui/` | The interface: `app.js`, `live.js` (wave and graph), `style.css` |
