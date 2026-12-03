"""Small per-drive notes and favorites stored alongside the drive database."""


class Memories:
    def __init__(self, recorder):
        self.recorder = recorder
        with recorder.lock:
            recorder.db.execute('''CREATE TABLE IF NOT EXISTS drive_memories (
                session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                note TEXT NOT NULL DEFAULT '', favorite INTEGER NOT NULL DEFAULT 0
            )''')
            recorder.db.commit()

    def get(self, session_id):
        if not self._valid(session_id):
            return {'note': '', 'favorite': False}
        with self.recorder.lock:
            row = self.recorder.db.execute(
                'SELECT note, favorite FROM drive_memories WHERE session_id=?', (session_id,)).fetchone()
        return {'note': row[0], 'favorite': bool(row[1])} if row else {'note': '', 'favorite': False}

    def save(self, session_id, note=None, favorite=None):
        if not self._valid(session_id):
            raise ValueError('Invalid drive id')
        with self.recorder.lock:
            exists = self.recorder.db.execute('SELECT 1 FROM sessions WHERE id=?', (session_id,)).fetchone()
            if not exists:
                raise ValueError('Drive not found')
            old = self.recorder.db.execute(
                'SELECT note,favorite FROM drive_memories WHERE session_id=?', (session_id,)).fetchone()
            current_note, current_favorite = old if old else ('', 0)
            current_note = current_note if note is None else str(note)[:4000]
            current_favorite = current_favorite if favorite is None else int(bool(favorite))
            self.recorder.db.execute('''INSERT INTO drive_memories(session_id,note,favorite) VALUES(?,?,?)
                ON CONFLICT(session_id) DO UPDATE SET note=excluded.note,favorite=excluded.favorite''',
                (session_id, current_note, current_favorite))
            self.recorder.db.commit()
        return {'note': current_note, 'favorite': bool(current_favorite)}

    @staticmethod
    def _valid(session_id):
        return (isinstance(session_id, str) and len(session_id) == 32 and
                all(c in '0123456789abcdef' for c in session_id))
