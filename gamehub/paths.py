import ctypes
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "tools")
DATA = os.environ.get("GAMEHUB_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", "."), "GameHub")
GAMES = os.environ.get("GAMEHUB_GAMES") or os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Games")


def spawn(cmd, **kw):
    """Start another program without passing on this exe's private DLL folder or settings."""
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1", **kw.pop("env", {})}
    return subprocess.Popen(cmd, env=env, close_fds=True, **kw)
