"""What GameHub needs to know about the real Steam program, when a game insists on it."""
import psutil

from .providers import HKCU, reg


def running():
    return any((p.info["name"] or "").lower() == "steam.exe" for p in psutil.process_iter(["name"]))


def ready():
    """Running and signed in, so games can talk to it."""
    return running() and bool(reg(HKCU, r"Software\Valve\Steam\ActiveProcess", "ActiveUser"))


def playing():
    return running() and bool(reg(HKCU, r"Software\Valve\Steam", "RunningAppID"))
