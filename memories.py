"""Drive names, notes, and favorites stored alongside the drive database."""


class Memories:
    def __init__(self, recorder):
        self.recorder = recorder
        with recorder.lock, recorder.db:
            recorder.db.execute('''CREATE TABLE IF NOT EXISTS drive_memories (
                session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                note TEXT NOT NULL DEFAULT '', favorite INTEGER NOT NULL DEFAULT 0,
                name TEXT NOT NULL DEFAULT ''
            )''')
            columns = recorder.db.execute('PRAGMA table_info(drive_memories)').fetchall()
            if not any(column[1] == 'name' for column in columns):
                recorder.db.execute("ALTER TABLE drive_memories ADD COLUMN name TEXT NOT NULL DEFAULT ''")

    def get(self, session_id):
        if not self._valid(session_id):
            return {'note': '', 'favorite': False, 'name': ''}
        with self.recorder.lock:
            row = self.recorder.db.execute(
                'SELECT note, favorite, name FROM drive_memories WHERE session_id=?', (session_id,)).fetchone()
        note, favorite, name = row or ('', 0, '')
        return {'note': note, 'favorite': bool(favorite), 'name': name}

    def save(self, session_id, note=None, favorite=None, name=None):
        if not self._valid(session_id):
            raise ValueError('Invalid drive id')
        with self.recorder.lock:
            exists = self.recorder.db.execute('SELECT 1 FROM sessions WHERE id=?', (session_id,)).fetchone()
            if not exists:
                raise ValueError('Drive not found')
            old = self.recorder.db.execute(
                'SELECT note,favorite,name FROM drive_memories WHERE session_id=?', (session_id,)).fetchone()
            current_note, current_favorite, current_name = old or ('', 0, '')
            current_note = current_note if note is None else str(note)[:4000]
            current_favorite = current_favorite if favorite is None else int(bool(favorite))
            current_name = current_name if name is None else ' '.join(str(name).split())[:80].rstrip()
            self.recorder.db.execute('''INSERT INTO drive_memories(session_id,note,favorite,name) VALUES(?,?,?,?)
                ON CONFLICT(session_id) DO UPDATE SET
                    note=excluded.note,favorite=excluded.favorite,name=excluded.name''',
                (session_id, current_note, current_favorite, current_name))
            self.recorder.db.commit()
        return {'note': current_note, 'favorite': bool(current_favorite), 'name': current_name}

    @staticmethod
    def _valid(session_id):
        return (isinstance(session_id, str) and len(session_id) == 32 and
                all(c in '0123456789abcdef' for c in session_id))
