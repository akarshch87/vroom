"""Optional archive of completed clips in a Drive for desktop folder."""
import filecmp
import json
import os
from pathlib import Path
import tempfile


def _read_json(file):
    try:
        return json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _stored_path(value):
    return Path(value) if isinstance(value, str) and Path(value).is_absolute() else None


def _write_json(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=file.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(value, stream)
        temporary.replace(file)
    finally:
        temporary.unlink(missing_ok=True)


def _google_drive_status():
    if os.name != 'nt':
        return False, None
    import ctypes
    from ctypes import wintypes

    # Check the Drive label before suggesting a mount. Never assume G: belongs to Google Drive.
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetVolumeInformationW.argtypes = (
        wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPDWORD,
        wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPWSTR, wintypes.DWORD,
    )
    mask = kernel.GetLogicalDrives()
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = f'{chr(65 + index)}:\\'
        if kernel.GetDriveTypeW(ctypes.c_wchar_p(root)) not in (3, 4):
            continue
        label = ctypes.create_unicode_buffer(261)
        if kernel.GetVolumeInformationW(root, label, len(label), None, None, None, None, 0):
            if label.value.casefold().startswith('google drive'):
                return True, root
    installed = any((Path(base) / 'Google' / 'Drive File Stream').is_dir()
                    for base in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'),
                                 os.environ.get('LOCALAPPDATA')) if base)
    return installed, None


class RecordingStorage:
    def __init__(self, directory):
        self.settings = Path(directory) / 'recording-storage.json'
        self.destination = _stored_path(_read_json(self.settings))

    def status(self):
        installed, mount = _google_drive_status()
        try:
            reachable = bool(self.destination and self.destination.is_dir())
        except OSError:
            reachable = False
        return {'folder': str(self.destination) if self.destination else None,
                'reachable': reachable, 'installed': installed, 'mount': mount}

    def select(self, folder):
        destination = Path(folder).resolve(strict=True) if folder else None
        if destination:
            if not destination.is_dir():
                raise ValueError('Choose an existing folder in Google Drive.')
            local = (self.settings.parent / 'videos').resolve()
            if destination == local or local in destination.parents:
                raise ValueError('Choose a folder outside the vroom videos folder.')
            with tempfile.NamedTemporaryFile(dir=destination, suffix='.part', delete=False) as test:
                probe = Path(test.name)
            probe.unlink()
        _write_json(self.settings, str(destination) if destination else None)
        self.destination = destination
        return self.status()

    @staticmethod
    def _reference(local):
        return local.with_suffix('.location.json')

    def archived_path(self, local):
        record = _read_json(self._reference(local))
        folder = _stored_path(record.get('folder') if isinstance(record, dict) else record)
        return folder / local.name if folder else None

    def estimated_offset(self, local):
        record = _read_json(self._reference(local))
        value = record.get('estimated_offset') if isinstance(record, dict) else None
        return value if type(value) in (float, int) else None

    def archive(self, local, *, estimated_offset=None, cancel=None):
        destination = self.destination
        if not destination:
            return local
        saved = destination / local.name
        temporary = None
        try:
            if not destination.is_dir():
                raise OSError('The Google Drive folder is unavailable.')
            if saved.exists():
                if not filecmp.cmp(local, saved, shallow=False):
                    raise OSError('The Google Drive folder already contains a different file with this name.')
            else:
                with local.open('rb') as source, tempfile.NamedTemporaryFile(
                        dir=destination, suffix='.part', delete=False) as target:
                    temporary = Path(target.name)
                    while chunk := source.read(1024 * 1024):
                        if cancel and cancel.is_set():
                            raise InterruptedError('The transfer was interrupted.')
                        target.write(chunk)
                    target.flush()
                    os.fsync(target.fileno())
                if temporary.stat().st_size != local.stat().st_size:
                    raise OSError('The Google Drive copy is incomplete.')
                if saved.exists():
                    raise OSError('The Google Drive folder already contains this recording.')
                temporary.rename(saved)
            _write_json(self._reference(local), {'folder': str(destination), 'estimated_offset': estimated_offset})
            local.unlink()
            return saved
        except OSError as error:
            raise RuntimeError(f'Video saved locally. Could not finish archiving to Google Drive. {error}') from error
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
