import plistlib
import sys
from pathlib import Path, PurePosixPath

if sys.platform == "win32":
    import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "study-kit"
MAC_LABEL = "io.github.plagudoktor0.studykit"


def supported() -> bool:
    """Start at login works on Windows (registry) and macOS (a LaunchAgent)."""
    return sys.platform in ("win32", "darwin")


def label() -> str:
    """What the checkbox says."""
    return "Start with Mac" if sys.platform == "darwin" else "Start with Windows"


# ---------- Windows ----------


def command() -> str:
    """The command Windows should run at login."""
    if getattr(sys, "frozen", False):  # running as the built .exe
        return f'"{sys.executable}"'
    # running from source: pythonw has no black console window
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pythonw}" -m studykit.gui'


# ---------- macOS ----------


def mac_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"


def mac_arguments() -> list[str]:
    """What macOS should run at login: the .app if we are one, else this Python."""
    if getattr(sys, "frozen", False):
        for parent in PurePosixPath(sys.executable).parents:
            if parent.suffix == ".app":
                return ["/usr/bin/open", "-a", str(parent)]
        return [sys.executable]
    return [sys.executable, "-m", "studykit.gui"]


def mac_plist() -> dict:
    return {"Label": MAC_LABEL, "ProgramArguments": mac_arguments(), "RunAtLoad": True}


# ---------- Both ----------


def is_enabled() -> bool:
    if sys.platform == "darwin":
        return mac_plist_path().exists()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except FileNotFoundError:
        return False


def enable() -> None:
    if sys.platform == "darwin":
        path = mac_plist_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(mac_plist()))
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command())


def disable() -> None:
    if sys.platform == "darwin":
        mac_plist_path().unlink(missing_ok=True)
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP_NAME)
    except FileNotFoundError:
        pass  # already not enabled
