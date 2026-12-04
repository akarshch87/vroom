"""Local names and summaries for cars observed in saved drives."""
from analysis_tools import garage_summary
import json
from pathlib import Path


class Garage:
    def __init__(self, recorder):
        self.recorder = recorder
        with recorder.lock:
            recorder.db.execute('CREATE TABLE IF NOT EXISTS car_names (ordinal INTEGER PRIMARY KEY, name TEXT NOT NULL)')
            recorder.db.commit()

    def names(self):
        try:
            catalog = json.loads((Path(__file__).resolve().parent / 'car_catalog.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            catalog = {}
        with self.recorder.lock:
            rows = self.recorder.db.execute('SELECT ordinal,name FROM car_names').fetchall()
        catalog.update({str(ordinal): name for ordinal, name in rows})
        return catalog

    def rename(self, ordinal, name):
        if not isinstance(ordinal, int):
            raise ValueError('Invalid car')
        name = str(name).strip()[:150]
        with self.recorder.lock:
            if name:
                self.recorder.db.execute('INSERT OR REPLACE INTO car_names VALUES (?,?)', (ordinal, name))
            else:
                self.recorder.db.execute('DELETE FROM car_names WHERE ordinal=?', (ordinal,))
            self.recorder.db.commit()

    def summary(self):
        return garage_summary(self.recorder.sessions(), self.names())
