"""Downloads the four download tools GameHub uses from their official GitHub releases,
and keeps them only if they are exactly the versions GameHub was tested with."""
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gamehub", "tools")
TOOLS = [  # (file, release address, file inside a zip or None, sha256)
    ("legendary.exe", "https://github.com/derrod/legendary/releases/download/0.21.1/legendary_windows_x64.exe", None,
     "6be77857dc0a6dd33ea7442ce8b5291944ec6da53757f81ca95b57ce794baf5b"),
    ("gogdl.exe", "https://github.com/Heroic-Games-Launcher/heroic-gogdl/releases/download/v1.4.1/gogdl_windows_x86_64.exe", None,
     "ae91ff7fd5dab8d1231b374cfe6f4c8802cee26a20016f2f34b527df033f1861"),
    ("nile.exe", "https://github.com/imLinguin/nile/releases/download/v1.2.0/nile_windows_x86_64.exe", None,
     "6531790c59f78cea4a8743bf0582d5afda7fb887f5c143391d7339ad0f42ab88"),
    (r"depot\DepotDownloader.exe", "https://github.com/SteamRE/DepotDownloader/releases/download/DepotDownloader_3.4.0/DepotDownloader-windows-x64.zip",
     "DepotDownloader.exe", "6281279efce8f1e20db9532a58e42382f81afb9e3827a8b965ffcb43fbe4531f"),
]


def main():
    for name, url, inner, sha in TOOLS:
        path = os.path.join(HERE, name)
        if os.path.isfile(path) and hashlib.sha256(open(path, "rb").read()).hexdigest() == sha:
            print("ok      ", name)
            continue
        print("download", name)
        data = urllib.request.urlopen(url, timeout=120).read()
        if inner:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                data = z.read(inner)
                extra = [n for n in z.namelist() if n.upper().startswith("LICENSE")]
                licence = z.read(extra[0]) if extra else None
        if hashlib.sha256(data).hexdigest() != sha:
            sys.exit(f"{name}: the downloaded file is not the tested version, stopped")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        if inner and licence:
            with open(os.path.join(os.path.dirname(path), "LICENSE"), "wb") as f:
                f.write(licence)


if __name__ == "__main__":
    main()
