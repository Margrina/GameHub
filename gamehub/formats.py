"""Readers for the file formats launchers use: Steam VDF (text + binary) and protobuf."""
import re
import struct

_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|([{}])')


def text_vdf(text):
    root = {}
    stack, key = [root], None
    for m in _TOKEN.finditer(text):
        brace = m.group(2)
        if brace == "{":
            child = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            s = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
            if key is None:
                key = s
            else:
                stack[-1][key] = s
                key = None
    return root


def ci(d, *path):
    """Case-insensitive nested lookup (Steam changes key casing between versions)."""
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p) if p in d else next((v for k, v in d.items() if k.lower() == p.lower()), None)
    return d


def _cstr(b, p):
    e = b.index(0, p)
    return b[p:e].decode("utf-8", "replace"), e + 1


def binary_vdf(b, p, keys=None):
    out = {}
    while True:
        t = b[p]
        p += 1
        if t == 8:
            return out, p
        if keys is not None:
            k = keys[struct.unpack_from("<I", b, p)[0]]
            p += 4
        else:
            k, p = _cstr(b, p)
        if t == 0:
            out[k], p = binary_vdf(b, p, keys)
        elif t == 1:
            out[k], p = _cstr(b, p)
        elif t in (2, 3, 4, 6):
            out[k] = struct.unpack_from("<i", b, p)[0]
            p += 4
        elif t in (7, 10):
            out[k] = struct.unpack_from("<q", b, p)[0]
            p += 8
        else:
            raise ValueError(f"vdf type {t}")


def steam_appinfo(path):
    """{appid: common section + how the game is started} from appinfo.vdf (v27, v28 and v29 layouts)."""
    with open(path, "rb") as f:
        b = f.read()
    ver = b[0]                                  # 0x27 / 0x28 / 0x29
    keys, p, head = None, 8, 40 if ver == 0x27 else 60
    if ver >= 0x29:
        st = struct.unpack_from("<q", b, 8)[0]
        n, q, keys = struct.unpack_from("<I", b, st)[0], st + 4, []
        for _ in range(n):
            s, q = _cstr(b, q)
            keys.append(s)
        p = 16
    apps = {}
    while True:
        appid = struct.unpack_from("<I", b, p)[0]
        if appid == 0:
            return apps
        size = struct.unpack_from("<I", b, p + 4)[0]
        try:
            d, _ = binary_vdf(b, p + 8 + head, keys)
            apps[appid] = {**(ci(d, "appinfo", "common") or {}), "launch": ci(d, "appinfo", "config", "launch")}
        except (ValueError, IndexError, struct.error):
            pass
        p += 8 + size


def steam_package_apps(path):
    """Every appid that belongs to a package licensed to this machine's Steam account."""
    with open(path, "rb") as f:
        b = f.read()
    skip = 36 if b[0] >= 0x28 else 28
    p, owned = 8, set()
    while True:
        pid = struct.unpack_from("<I", b, p)[0]
        if pid == 0xFFFFFFFF:
            return owned
        d, p = binary_vdf(b, p + skip)
        owned.update((d.get(str(pid), {}).get("appids") or {}).values())


def protobuf(b):
    """Flat list of (field, value) for one protobuf message."""
    p, out = 0, []

    def varint():
        nonlocal p
        r = s = 0
        while True:
            c = b[p]
            p += 1
            r |= (c & 127) << s
            s += 7
            if c < 128:
                return r

    while p < len(b):
        tag = varint()
        w = tag & 7
        if w == 0:
            v = varint()
        elif w == 2:
            n = varint()
            v = b[p:p + n]
            p += n
        elif w in (1, 5):
            n = 8 if w == 1 else 4
            v = b[p:p + n]
            p += n
        else:
            raise ValueError("protobuf wire type")
        out.append((tag >> 3, v))
    return out
