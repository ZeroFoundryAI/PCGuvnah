"""Local Windows game discovery. Only a live process identity leaves this module."""

import ntpath
import os

import psutil

from .priority import CATEGORIES, protected

# Launchers, desktop shells and call or recording tools must not own game policy.
EXCLUDED = frozenset().union(
    *CATEGORIES.values(),
    {
        "steam.exe",
        "steamwebhelper.exe",
        "epicgameslauncher.exe",
        "epicwebhelper.exe",
        "gamebar.exe",
        "gamebarftserver.exe",
        "xboxpcapp.exe",
        "battle.net.exe",
        "explorer.exe",
        "shellexperiencehost.exe",
        "startmenuexperiencehost.exe",
        "searchhost.exe",
        "applicationframehost.exe",
        "lockapp.exe",
        "logonui.exe",
        "systemsettings.exe",
        "taskmgr.exe",
        "securityhealthsystray.exe",
        "msmpeng.exe",
        "dwm.exe",
        "winlogon.exe",
        "svchost.exe",
        "runtimebroker.exe",
    },
)


def eligible(name):
    return bool(
        name and name.casefold().endswith(".exe") and name.casefold() not in EXCLUDED
    )


def catalog():
    """Use only the executable match field. No titles, accounts, GUIDs or logging."""
    entries = set()
    if os.name != "nt":
        return entries
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"System\GameConfigStore\Children"
        ) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as entry:
                        path, kind = winreg.QueryValueEx(entry, "MatchedExeFullPath")
                        if kind == winreg.REG_SZ and path and ntpath.isabs(path):
                            entries.add(ntpath.normcase(ntpath.normpath(path)))
                except OSError:
                    continue
    except OSError:
        pass
    return entries


def recognized(executable, known):
    path = ntpath.normcase(ntpath.normpath(executable))
    name = ntpath.basename(path)
    if not eligible(name) or not ntpath.isabs(path):
        return False
    if path in known:
        return True
    layout = path.replace(ntpath.sep, "/")
    if "/steamapps/common/" in layout or "/xboxgames/" in layout:
        return not any(
            token in name
            for token in (
                "launcher",
                "crashreport",
                "setup",
                "unins",
                "updater",
                "helper",
            )
        )
    return (
        name.endswith(("-win64-shipping.exe", "-win32-shipping.exe"))
        and "/binaries/" in layout
    )


class Game:
    """Track one game across focus changes, start a new session on game switches."""

    def __init__(self):
        self.key = None
        self.manual = False
        self.known = catalog()
        self.refresh = None
        self.cached = None

    def detect(self, front, names, selected, manual, now):
        from .target import identify

        if self.refresh is None:
            self.refresh = now + 45
        elif now >= self.refresh:
            self.refresh = now + 45
            if not self.key or self.key[0] != front:
                self.known = catalog()
                self.cached = None
        if self.key:
            try:
                if (
                    self.key[0] not in names
                    or identify(self.key[0]) != self.key
                    or (self.manual and self.key != manual)
                ):
                    self.key = None
            except (psutil.Error, OSError, ValueError):
                self.key = None
        if not self.key:
            self.manual = False
        # The running foreground game is observed even if another job is pinned.
        # A pinned game can also be selected before bringing its window forward.
        for pid in dict.fromkeys((front, selected[0] if selected else 0)):
            name = names.get(pid, "")
            if not pid or not eligible(name):
                continue
            try:
                key = identify(pid)
                if self.key == key:
                    break
                if protected(pid):
                    continue
                if manual == key:
                    self.key, self.manual = key, True
                    break
                if self.cached == key:
                    continue
                p = psutil.Process(pid)
                if p.create_time() != key[1] or not p.is_running():
                    continue
                if recognized(p.exe(), self.known):
                    self.key, self.manual = key, False
                    break
                self.cached = key
            except (psutil.Error, OSError, ValueError):
                continue
        return self.key
