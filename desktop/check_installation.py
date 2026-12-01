"""Exercise the normal installer and uninstaller dialogs on a clean Windows CI user."""
import ctypes
import json
import os
import subprocess
import time
import winreg
from pathlib import Path

TITLE = 'VoiceDock · 看不动了，就听吧'
KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\VoiceDockReader'
user32 = ctypes.windll.user32
user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
user32.FindWindowW.restype = ctypes.c_void_p
user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
user32.GetDlgItem.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetDlgItem.restype = ctypes.c_void_p


def wait_for(test, message, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(.2)
    raise RuntimeError(message)


def dialog(title, result, single_ok=False):
    handle = wait_for(lambda: user32.FindWindowW('#32770', title), f'Missing dialog: {title}')
    # Windows can assign IDCANCEL (2) to the only OK button in an informational box.
    # Click the real control rather than sending a menu-style WM_COMMAND to the box.
    button = wait_for(lambda: user32.GetDlgItem(handle, result) or
                     (user32.GetDlgItem(handle, 2) if single_ok else None),
                     f'Missing confirmation button: {title}')
    user32.PostMessageW(button, 0xF5, 0, 0)


def registered():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY):
            return True
    except FileNotFoundError:
        return False


def main():
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.name != 'nt':
        raise SystemExit('This test requires a clean Windows GitHub Actions runner.')
    target = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'VoiceDockReader'
    if target.exists() or registered():
        raise SystemExit('Refusing to replace an existing VoiceDock installation.')
    executable = Path(__file__).resolve().parents[1] / 'release' / 'VoiceDock.exe'
    shortcuts = []
    for identifier, suffix in ((0x10, 'VoiceDock.lnk'), (0x02, 'VoiceDock/VoiceDock.lnk')):
        buffer = ctypes.create_unicode_buffer(32768)
        assert ctypes.windll.shell32.SHGetFolderPathW(None, identifier, None, 0, buffer) == 0
        shortcuts.append(Path(buffer.value) / suffix)
    if any(path.exists() for path in shortcuts):
        raise SystemExit('Refusing to replace an existing VoiceDock shortcut.')
    subprocess.Popen([str(executable)], creationflags=subprocess.CREATE_NO_WINDOW)
    wait_for(lambda: user32.FindWindowW('#32770', '安装 VoiceDock'), 'Installer did not ask for confirmation.')
    duplicate_setup = subprocess.Popen([str(executable)], creationflags=subprocess.CREATE_NO_WINDOW)
    dialog('VoiceDock 安装正在进行', 1, single_ok=True)
    assert duplicate_setup.wait(timeout=30) == 0
    assert user32.FindWindowW('#32770', '安装 VoiceDock')
    assert not target.exists() and not registered()
    dialog('安装 VoiceDock', 1)
    installed = target / 'VoiceDock.exe'
    handle = wait_for(lambda: user32.FindWindowW(None, TITLE), 'Installed application did not open.')
    assert installed.is_file() and (target / 'extension/manifest.json').is_file()
    assert registered()
    assert all(path.is_file() for path in shortcuts)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        expected = json.loads((target / 'extension/manifest.json').read_text(encoding='utf-8'))['version']
        assert winreg.QueryValueEx(key, 'DisplayVersion')[0] == expected
        assert Path(winreg.QueryValueEx(key, 'InstallLocation')[0]) == target
    # Duplicate launches focus the existing window; running programs cannot be uninstalled.
    duplicate = subprocess.Popen([str(installed)], creationflags=subprocess.CREATE_NO_WINDOW)
    assert duplicate.wait(timeout=30) == 0
    assert user32.FindWindowW(None, TITLE) == handle
    blocked = subprocess.Popen([str(installed), '--uninstall'], creationflags=subprocess.CREATE_NO_WINDOW)
    dialog('VoiceDock 正在运行', 1, single_ok=True)
    assert blocked.wait(timeout=30) == 0
    assert installed.is_file() and registered()
    user32.PostMessageW(handle, 0x10, 0, 0)
    wait_for(lambda: not user32.FindWindowW(None, TITLE), 'Installed window did not close.')
    # The one-file bootloader can keep the installed EXE open briefly after Tk exits.
    time.sleep(2)
    data = Path(os.environ['LOCALAPPDATA']) / 'VoiceDockReader'
    data.mkdir(exist_ok=True)
    sentinel = data / 'installation-test-preserved.txt'
    sentinel.write_text('Keep user preferences on uninstall.', encoding='utf-8')
    # Reinstall through the same entry point used for downloaded updates.
    subprocess.Popen([str(executable)], creationflags=subprocess.CREATE_NO_WINDOW)
    dialog('安装 VoiceDock', 1)
    handle = wait_for(lambda: user32.FindWindowW(None, TITLE), 'Updated application did not open.')
    assert sentinel.is_file()
    user32.PostMessageW(handle, 0x10, 0, 0)
    wait_for(lambda: not user32.FindWindowW(None, TITLE), 'Updated window did not close.')
    time.sleep(2)
    subprocess.Popen([str(installed), '--uninstall'], creationflags=subprocess.CREATE_NO_WINDOW)
    dialog('卸载 VoiceDock', 6)
    wait_for(lambda: not target.exists() and not registered(), 'Uninstall did not remove program files and registration.', 90)
    assert all(not path.exists() for path in shortcuts)
    assert sentinel.read_text(encoding='utf-8') == 'Keep user preferences on uninstall.'
    sentinel.unlink()
    print('Native install, concurrent installer prevention, single-instance launch, running uninstall prevention, reinstall/update, close, uninstall and data preservation passed.')


if __name__ == '__main__':
    main()
