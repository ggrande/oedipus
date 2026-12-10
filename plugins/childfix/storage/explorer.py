"""Set the Explorer presentation of a mounted ChildFix volume for its Windows user."""
import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import winreg

from store import volume_name

LABEL = "Codex Oedipus Storage"
MOUNTS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2"
DRIVES = r"Software\Classes\Applications\Explorer.exe\Drives"


def registry_value(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except FileNotFoundError:
        return None


def set_owned(key, name, value, remove=False):
    current = registry_value(key, name)
    if remove and current == value:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.DeleteValue(handle, name)
        return True
    if not remove and current is None:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
            winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, value)
        return True
    return False


def matching_drive(unc):
    lookup = ctypes.WinDLL("mpr").WNetGetConnectionW
    lookup.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    matches = []
    for root in os.listdrives():
        letter = Path(root).drive
        target = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(target))
        if lookup(letter, target, ctypes.byref(size)) == 0 and target.value.casefold() == unc.casefold():
            matches.append(letter[0])
    if len(matches) != 1:
        raise ValueError("Expected one mapped drive for the selected ChildFix store.")
    return matches[0]


def apply(store, source_icon=None, restore=False):
    unc = volume_name(store.resolve()).replace("/", "\\")
    mount_key = MOUNTS + "\\" + unc.replace("\\", "#")
    icon_dir = Path(os.environ["LOCALAPPDATA"])/"Oedipus"/"ChildFix"/"Explorer"
    share = unc.split("\\")[-1]
    # A distinct path also invalidates the icon cached by already-open Explorer windows.
    icon = icon_dir/(share + "-outline.ico")
    old_icon = icon_dir/(share + ".ico")
    resource = f'"{icon}",0'
    letter = None if restore else matching_drive(unc)
    changed = set_owned(mount_key, "_LabelFromReg", LABEL, restore)
    if source_icon and not restore:
        data = source_icon.read_bytes()
        if not icon.is_file() or icon.read_bytes() != data:
            icon.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=icon.parent) as temp:
                pending = Path(temp)/"icon.ico"
                pending.write_bytes(data)
                os.replace(pending, icon)
            changed = True
    # Explorer stores custom drive icons by letter. Clear our previous letter
    # when a repair moves this particular volume. Preserve user-supplied icons.
    for candidate in "DEFGHIJKLMNOPQRSTUVWXYZ":
        key = DRIVES + f"\\{candidate}\\DefaultIcon"
        if restore or icon.exists():
            changed |= set_owned(key, "", f'"{old_icon}",0', remove=True)
        if candidate != letter or icon.exists():
            changed |= set_owned(key, "", resource, remove=candidate != letter)
    if restore:
        icon.unlink(missing_ok=True)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, MOUNTS) as mounts:
            for index in range(winreg.QueryInfoKey(mounts)[0]):
                name = winreg.EnumKey(mounts, index)
                if re.fullmatch(r"##childfix-local#[a-f0-9]{24}", name, re.I):
                    key = MOUNTS + "\\" + name
                    if registry_value(key, "OedipusLabelOwner") == unc:
                        changed |= set_owned(key, "_LabelFromReg", LABEL, remove=True)
                        set_owned(key, "OedipusLabelOwner", unc, remove=True)
    if restore or icon.exists():
        old_icon.unlink(missing_ok=True)
    if changed:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    if letter:
        root = ctypes.c_wchar_p(letter + ":\\")
        ctypes.windll.shell32.SHChangeNotify(0x2000, 5, root, None)  # SHCNE_UPDATEITEM, SHCNF_PATHW
        ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-File",
                        str(Path(__file__).with_name("Refresh-ExplorerView.ps1")),
                        "-Letter", letter, "-Share", unc], check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("--icon", type=Path)
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    apply(args.store, args.icon, args.restore)
