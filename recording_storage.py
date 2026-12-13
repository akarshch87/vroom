"""Optional archive of completed clips in a Drive for desktop folder."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sqlite3
import tempfile
from contextlib import closing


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


MD5_TEXT = re.compile(rb'(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])')


def drive_app_databases():
    """Google Drive for desktop's own file lists, one per signed-in account."""
    base = os.environ.get('LOCALAPPDATA')
    if os.name != 'nt' or not base:
        return []
    return sorted(Path(base, 'Google', 'DriveFS').glob('*/metadata_sqlite_db'))


def drive_app_checksums(name, size, databases=None):
    """Google's MD5s for a file Drive for desktop says it has uploaded: it has a cloud ID and this exact size.

    Drive for desktop keeps its file list in a database that it has open, so a copy is read, never the original.
    A file still waiting to upload has no row with a cloud ID yet. Returns an empty set when nothing confirms it.
    """
    found = set()
    for database in drive_app_databases() if databases is None else databases:
        with tempfile.TemporaryDirectory(prefix='vroom-drive-check-') as folder:
            copy = Path(folder) / 'metadata.db'
            try:
                shutil.copyfile(database, copy)
                for suffix in ('-wal', '-shm'):
                    extra = database.with_name(database.name + suffix)
                    if extra.is_file():
                        shutil.copyfile(extra, copy.with_name(copy.name + suffix))
                with closing(sqlite3.connect(copy)) as db:
                    columns = {row[1] for row in db.execute('PRAGMA table_info(items)')}
                    trashed = ' AND NOT trashed' if 'trashed' in columns else ''
                    # CAST: a title or size stored as a different SQLite type would otherwise silently not match.
                    # proto is stored as text but holds raw bytes, so read it as a blob or SQLite can't decode it.
                    rows = db.execute(f'''SELECT CAST(id AS TEXT), CAST(proto AS BLOB) FROM items WHERE CAST(local_title AS TEXT)=?
                        AND CAST(file_size AS INTEGER)=?{trashed}''', (name, size)).fetchall()
            except (OSError, sqlite3.Error):
                continue
            for cloud_id, proto in rows:
                if isinstance(cloud_id, str) and cloud_id and not cloud_id.startswith('local') and isinstance(proto, bytes):
                    found.update(match.decode('ascii') for match in MD5_TEXT.findall(proto))
    return found


class RecordingStorage:
    def __init__(self, directory):
        self.settings = Path(directory) / 'recording-storage.json'
        saved = _read_json(self.settings)
        config = saved if isinstance(saved, dict) else {'folder': saved}
        self.destination = _stored_path(config.get('folder'))
        self.remote = config.get('remote') if isinstance(config.get('remote'), str) else None
        self.automatic = config.get('automatic') is True

    def _save(self, destination, remote, automatic):
        _write_json(self.settings, {'folder': str(destination) if destination else None,
                                    'remote': remote, 'automatic': automatic})
        self.destination, self.remote, self.automatic = destination, remote, automatic

    def _verifier(self):
        local = self.settings.parent / 'tools' / 'rclone.exe'
        return shutil.which('rclone') or (str(local) if local.is_file() else None)

    def can_confirm(self):
        """Whether vroom can ask Google if an upload finished: through rclone, or Google Drive for desktop."""
        return bool(self.remote and self._verifier() or drive_app_databases())

    def status(self):
        installed, mount = _google_drive_status()
        try:
            reachable = bool(self.destination and self.destination.is_dir())
        except OSError:
            reachable = False
        return {'folder': str(self.destination) if self.destination else None,
                'reachable': reachable, 'installed': installed, 'mount': mount,
                'remote': self.remote, 'automatic': self.automatic, 'verifier': bool(self._verifier()),
                'drive_app': bool(drive_app_databases())}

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
        if destination != self.destination:
            self._save(destination, None, False)
        return self.status()

    def configure(self, remote, automatic):
        remote = remote.strip() if isinstance(remote, str) else ''
        if remote and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_. -]*:[^\r\n\\]*', remote):
            raise ValueError('Enter the configured rclone path, such as drive:Vroom.')
        if automatic and (not self.destination or not (remote and self._verifier() or drive_app_databases())):
            raise ValueError('Choose a Google Drive folder before turning on automatic sync.')
        self._save(self.destination, remote or None, bool(automatic))
        return self.status()

    @staticmethod
    def _pending(local):
        return local.with_suffix('.upload.json')

    def queue(self, local):
        _write_json(self._pending(local), [str(self.destination), self.remote])

    def queued(self, local):
        return _read_json(self._pending(local)) == [str(self.destination), self.remote]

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

    @staticmethod
    def _rclone(executable, *args):
        try:
            return subprocess.run([executable, *args], capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=12, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise OSError('Google Drive verification is unavailable. The local video is safe.') from error

    def _cloud_hashes(self, executable, remote, local, size):
        """Google's MD5s for this recording, once Google has all of it. Empty while it's still uploading."""
        if not (remote and executable):
            # No rclone: ask Google Drive for desktop, which is already signed in.
            return drive_app_checksums(local.name, size), False
        name, subpath = remote.split(':', 1)
        path = name + ':' + '/'.join(part for part in (subpath.strip('/'), local.name) if part)
        result = self._rclone(executable, 'lsjson', path, '--stat', '--hash', '--hash-type', 'MD5',
                              '--retries', '1', '--low-level-retries', '1', '--contimeout', '5s', '--timeout', '5s')
        try:
            item = json.loads(result.stdout) if result.returncode == 0 else {}
            cloud_hash = item.get('Hashes', {}).get('MD5', '')
            if item.get('IsDir') or item.get('Size') != size or not re.fullmatch(r'[a-fA-F0-9]{32}', cloud_hash):
                return set(), True
        except (AttributeError, TypeError, ValueError):
            return set(), True
        return {cloud_hash.lower()}, True

    def _verify(self, executable, remote, local, size, cancel, progress):
        hashes, exact = self._cloud_hashes(executable, remote, local, size)
        if not hashes:
            return False
        digest = hashlib.md5(usedforsecurity=False)
        progress('checking', 0, size)
        with local.open('rb') as stream:
            while chunk := stream.read(4 * 1024 * 1024):
                if cancel and cancel.is_set():
                    raise InterruptedError('The transfer was interrupted.')
                digest.update(chunk)
                progress('checking', stream.tell(), size)
        if digest.hexdigest() in hashes:
            return True
        if exact:
            raise OSError('Google Drive returned a different checksum. The local video is safe.')
        return False  # Drive for desktop hasn't recorded Google's checksum for it yet: try again later.

    def archive(self, local, *, estimated_offset=None, cancel=None, progress=lambda *args: None):
        destination = self.destination
        if not destination:
            return local
        remote, verifier = self.remote, self._verifier()
        saved = destination / local.name
        temporary = None
        try:
            if not destination.is_dir():
                raise OSError('The Google Drive folder is unavailable.')
            if remote and verifier:
                remote_name = remote.split(':', 1)[0] + ':'
                profiles = self._rclone(verifier, 'listremotes', '--long')
                if profiles.returncode != 0 or not any(line.rstrip().split()[-1:] == ['drive'] and
                        line.lstrip().startswith(remote_name + ' ') for line in profiles.stdout.splitlines()):
                    raise OSError('Choose a configured Google Drive remote in rclone.')
            elif not drive_app_databases():
                raise OSError('Sign in to Google Drive for desktop, or configure rclone, to confirm uploads.')
            original = local.stat()
            size = original.st_size
            if saved.exists():
                if saved.stat().st_size != size:
                    raise OSError('The Google Drive folder already contains a different file with this name.')
            else:
                progress('copying', 0, size)
                with local.open('rb') as source, tempfile.NamedTemporaryFile(
                        dir=destination, suffix='.part', delete=False) as target:
                    temporary = Path(target.name)
                    while chunk := source.read(4 * 1024 * 1024):
                        if cancel and cancel.is_set():
                            raise InterruptedError('The transfer was interrupted.')
                        target.write(chunk)
                        progress('copying', source.tell(), size)
                    target.flush()
                    os.fsync(target.fileno())
                if temporary.stat().st_size != size:
                    raise OSError('The Google Drive copy is incomplete.')
                if saved.exists():
                    raise OSError('The Google Drive folder already contains this recording.')
                temporary.rename(saved)
            progress('verifying', size, size)
            if not self._verify(verifier, remote, local, size, cancel, progress):
                return None
            current = local.stat()
            if (current.st_size, current.st_mtime_ns) != (size, original.st_mtime_ns) or cancel and cancel.is_set():
                raise OSError('The local video changed or syncing was interrupted.')
            _write_json(self._reference(local), {'folder': str(destination), 'estimated_offset': estimated_offset})
            local.unlink()
            try:
                self._pending(local).unlink(missing_ok=True)
            except OSError:
                pass
            return saved
        except OSError as error:
            raise RuntimeError(f'Video saved locally. Could not finish archiving to Google Drive. {error}') from error
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
