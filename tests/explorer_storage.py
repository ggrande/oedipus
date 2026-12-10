"""Check the visible name and icon that Windows resolves for a disposable store."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import tempfile

from shared_storage import mounted
import explorer
from store import volume_name


class ShellFileInfo(ctypes.Structure):
    _fields_ = [("icon", wintypes.HICON), ("index", ctypes.c_int), ("attrs", wintypes.DWORD),
                ("display", wintypes.WCHAR * 260), ("kind", wintypes.WCHAR * 80)]


def shell_value(path, flag):
    info = ShellFileInfo()
    assert ctypes.windll.shell32.SHGetFileInfoW(str(path), 0, ctypes.byref(info), ctypes.sizeof(info), flag)
    return info.display


if __name__ == "__main__":
    package = subprocess.check_output(["powershell.exe","-NoProfile","-Command",
                                       "(Get-AppxPackage OpenAI.Codex).InstallLocation"], text=True).strip()
    logo = Path(package)/"app/resources/chatgpt-app-dark.ico"
    with tempfile.TemporaryDirectory(prefix="childfix-shell-") as temp:
        root = Path(temp)
        store = root/"store"
        with mounted(root) as drive:
            original = shell_value(drive, 0x1000)  # SHGFI_ICONLOCATION
            assert not explorer.registry_value(explorer.DRIVES + f"\\{drive.drive[0]}\\DefaultIcon", "")
            try:
                share = volume_name(store).rsplit("/", 1)[1]
                old = Path(os.environ["LOCALAPPDATA"])/"Oedipus"/"ChildFix"/"Explorer"/(share + ".ico")
                old.parent.mkdir(parents=True, exist_ok=True)
                old.write_bytes((logo.parent/"icon-chatgpt.ico").read_bytes())
                explorer.set_owned(explorer.DRIVES + f"\\{drive.drive[0]}\\DefaultIcon", "", f'"{old}",0')
                explorer.apply(store, logo)
                explorer.apply(store, logo)
                assert not old.exists()
                assert explorer.LABEL in shell_value(drive, 0x200)  # SHGFI_DISPLAYNAME
                assert Path(shell_value(drive, 0x1000)).read_bytes() == logo.read_bytes()
                assert drive.samefile(Path(volume_name(store)))
            finally:
                explorer.apply(store, restore=True)
            assert shell_value(drive, 0x1000) == original
            assert explorer.LABEL not in shell_value(drive, 0x200)
            print("Explorer resolved the new name and installed app icon, kept the drive accessible, and restored both defaults.")
