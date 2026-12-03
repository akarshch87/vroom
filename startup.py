"""Optional current-user Windows startup registration."""
import os
import subprocess
from pathlib import Path

NAME = 'vroom'
KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'


def command_for(root):
    return subprocess.list2cmdline([str(Path(root) / 'vroom.exe'), '--background'])


def enabled(root):
    if os.name != 'nt':
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, NAME)
            return value == command_for(root)
    except FileNotFoundError:
        return False


def set_enabled(root, enable):
    if os.name != 'nt':
        raise OSError('Windows startup is unavailable')
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        try:
            current, _ = winreg.QueryValueEx(key, NAME)
        except FileNotFoundError:
            current = None
        expected = command_for(root)
        if current is not None and current != expected:
            raise OSError('A different startup entry named vroom already exists')
        if enable:
            if not (Path(root) / 'vroom.exe').is_file():
                raise OSError('vroom.exe must be present to enable startup')
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, expected)
        elif current is not None:
            winreg.DeleteValue(key, NAME)
