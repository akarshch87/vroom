"""Where the drive library lives, moving it out of the code folder once, and rolling daily backups.

The drive library is every recorded drive, race name, note and video. It used to sit inside the code
folder, where a git command or a fresh copy of the code could wipe it. Now it lives in its own folder
(by default "vroom library" in your user folder), and a copy is saved every day.

Nothing here deletes or overwrites drive history. Moving copies the database and checks the copy
before using it, and leaves the old files where they were. Backups only ever delete older backups.
"""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time


DATABASES = ('drivebook.sqlite3', 'race-engineer.sqlite3')
SETTINGS = ('engineer-ai.json', 'recording-storage.json')
LIBRARY_ENV = 'VROOM_LIBRARY_DIR'
BACKUP_FOLDER = 'backups'
KEEP_BACKUPS = 7
BACKUP_EVERY = 24 * 60 * 60
MOVED_NOTE = 'LIBRARY MOVED - READ ME.txt'
MIGRATED = '.library-moved'  # Written in the new folder once a move from the code folder has finished.


def is_code_folder(directory):
    directory = Path(directory)
    return (directory / '.git').exists() or (directory / 'desktop_service.py').is_file()


def default_location():
    # Not Documents: on many PCs that folder syncs to OneDrive, which can corrupt a live database.
    return Path.home() / 'vroom library'


def _tables(db):
    return [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]


def _counts(path):
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
        return {table: db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in _tables(db)}


def copy_database(source, destination):
    """Copy a live SQLite database safely (it may be open elsewhere), then check nothing is missing."""
    source, destination = Path(source), Path(destination)
    partial = destination.with_name(destination.name + '.partial')
    if partial.exists():
        partial.unlink()
    before = _counts(source)
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as reader, closing(sqlite3.connect(partial)) as writer:
        reader.backup(writer)
        # One self-contained file: no side "-wal" file that could be separated from it when it is renamed.
        writer.execute('PRAGMA journal_mode=DELETE')
        if writer.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise OSError(f'The copy of {source.name} failed its check.')
    copied = _counts(partial)
    # Counted before the copy began: a recording may add rows while we copy, so later counts can only be higher.
    if any(copied.get(table, -1) < count for table, count in before.items() if table in copied) or set(copied) != set(before):
        raise OSError(f'The copy of {source.name} is missing rows.')
    os.replace(partial, destination)
    return copied


def prepare(home):
    """Return the folder the drive library lives in, moving it out of the code folder the first time."""
    home = Path(home)
    override = os.environ.get(LIBRARY_ENV)
    if override:
        target = Path(override)
    elif is_code_folder(home):
        target = default_location()
    else:
        return home
    target.mkdir(parents=True, exist_ok=True)
    # The move is finished only once the marker is written last, so a move cut short carries on next launch.
    # A database already in the new folder is never copied over: it may hold drives recorded since.
    if (target / MIGRATED).exists() or not (home / 'drivebook.sqlite3').exists():
        return target
    for name in DATABASES:
        if (home / name).exists() and not (target / name).exists():
            copy_database(home / name, target / name)
    for name in SETTINGS:
        if (home / name).is_file() and not (target / name).exists():
            shutil.copy2(home / name, target / name)
    videos = home / 'videos'
    if videos.is_dir():
        destination = target / 'videos'
        destination.mkdir(exist_ok=True)
        same_drive = os.path.splitdrive(str(videos.resolve()))[0].lower() == os.path.splitdrive(str(destination.resolve()))[0].lower()
        for item in videos.iterdir():
            if not item.is_file() or (destination / item.name).exists():
                continue
            if same_drive:
                os.replace(item, destination / item.name)  # A rename on the same drive: nothing is rewritten.
            else:
                shutil.copy2(item, destination / item.name)
    (target / MIGRATED).write_text(datetime.now().isoformat(), encoding='utf-8')
    try:
        (home / MOVED_NOTE).write_text(
            f'On {datetime.now():%B %d, %Y} vroom moved your drive library to:\n\n    {target}\n\n'
            'The drivebook.sqlite3 file in this folder is the old copy from before the move. vroom no longer uses it.\n'
            'It was left here on purpose, so nothing was lost. Daily backups are in the "backups" folder of the new location.\n',
            encoding='utf-8')
    except OSError:
        pass
    return target


class Backups:
    """Copy the library databases once a day, keeping the newest few copies."""

    def __init__(self, library, keep=KEEP_BACKUPS):
        self.library = Path(library)
        self.folder = self.library / BACKUP_FOLDER
        self.keep = keep
        self.task = None
        self.state = None

    def existing(self):
        if not self.folder.is_dir():
            return []
        # backup.json is written last, so only whole backups count (and only those are ever pruned).
        return sorted((item for item in self.folder.iterdir() if item.is_dir() and (item / 'backup.json').exists()
                       and (item / 'drivebook.sqlite3').exists()),
                      key=lambda item: item.name)

    def due(self, now=None):
        backups = self.existing()
        if not backups:
            return True
        now = time.time() if now is None else now
        return now - (backups[-1] / 'drivebook.sqlite3').stat().st_mtime >= BACKUP_EVERY

    def run(self):
        stamp = datetime.now().strftime('%Y-%m-%d %H%M')
        destination = self.folder / stamp
        if (destination / 'backup.json').exists():
            return destination  # Already made this minute.
        destination.mkdir(parents=True, exist_ok=True)
        try:
            for name in DATABASES:
                if (self.library / name).exists():
                    copy_database(self.library / name, destination / name)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)  # A half-made backup must not count as one.
            raise
        (destination / 'backup.json').write_text(json.dumps({'made': datetime.now().isoformat()}), encoding='utf-8')
        # Only whole, checked backups count, and only those are ever removed.
        backups = self.existing()
        for old in backups[:-self.keep] if len(backups) > self.keep else []:
            shutil.rmtree(old, ignore_errors=True)
        self.state = dict(last=stamp, folder=str(self.folder), count=min(len(backups), self.keep))
        return destination

    def start_if_due(self):
        if self.task and self.task.is_alive():
            return
        try:
            if not self.due():
                return
        except OSError:
            return

        def work():
            try:
                self.run()
            except (OSError, sqlite3.Error) as error:
                self.state = dict(error=str(error), folder=str(self.folder))

        self.task = threading.Thread(target=work, daemon=True, name='library-backup')
        self.task.start()

    def status(self):
        backups = self.existing()
        return dict(folder=str(self.folder), count=len(backups), last=backups[-1].name if backups else None,
                    error=(self.state or {}).get('error'))
