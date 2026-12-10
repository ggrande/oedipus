"""Set the Explorer presentation of a mounted ChildFix volume for its Windows user."""
import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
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
    icon = Path(os.environ["LOCALAPPDATA"])/"Oedipus"/"ChildFix"/"Explorer"/(unc.split("\\")[-1] + ".ico")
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
        if candidate != letter or icon.exists():
            changed |= set_owned(key, "", resource, remove=candidate != letter)
    if restore:
        icon.unlink(missing_ok=True)
    if changed:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("--icon", type=Path)
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    apply(args.store, args.icon, args.restore)
