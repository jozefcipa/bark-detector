"""SQLite storage. Every call opens its own short connection, so the audio thread and the
web threads never share one; WAL mode lets reads run alongside writes."""
import hashlib
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .episodes import Episode

# Until first saved in the dashboard
DEFAULT_SETTINGS = {'quiet_from': '22:00', 'quiet_to': '07:00', 'relay_delay_s': '5', 'bark_gap_s': '3', 'relay_hold_s': '0'}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS episodes (
  id           INTEGER PRIMARY KEY,
  start_ts     REAL NOT NULL,          -- unix seconds, UTC
  end_ts       REAL NOT NULL,
  duration_s   REAL NOT NULL,
  hits         INTEGER NOT NULL,
  peak_score   REAL NOT NULL,
  quiet        INTEGER NOT NULL,       -- 1 if quiet mode was on at any point
  relay_stopped INTEGER NOT NULL,      -- 1 if Stop relay was pressed during it
  relay_delayed INTEGER NOT NULL DEFAULT 0  -- 1 if it ended before barking for relay_delay_s
);
CREATE INDEX IF NOT EXISTS episodes_start ON episodes(start_ts);

CREATE TABLE IF NOT EXISTS hits (
  ts          REAL NOT NULL,
  score       REAL NOT NULL,
  episode_id  INTEGER REFERENCES episodes(id)
);
CREATE INDEX IF NOT EXISTS hits_ts ON hits(ts);

CREATE TABLE IF NOT EXISTS settings (  -- values edited in the dashboard
  key    TEXT PRIMARY KEY,             -- quiet_from, quiet_to, relay_delay_s, bark_gap_s, relay_hold_s
  value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS access_codes (  -- one per person, managed with `bark_detector codes`
  name        TEXT PRIMARY KEY,
  hash        TEXT NOT NULL UNIQUE,  -- SHA-256 of the code, so a copied database reveals no working code
  created_at  REAL NOT NULL
);
'''


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)
            if 'relay_delayed' not in {r['name'] for r in db.execute('PRAGMA table_info(episodes)')}:
                db.execute('ALTER TABLE episodes ADD COLUMN relay_delayed INTEGER NOT NULL DEFAULT 0')

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:  # commits, or rolls back on error
                yield db
        finally:
            db.close()

    def save_episode(self, ep: Episode, quiet: bool, relay_stopped: bool, relay_delayed: bool = False) -> int:
        with self._db() as db:
            cur = db.execute(
                'INSERT INTO episodes (start_ts, end_ts, duration_s, hits, peak_score, quiet, relay_stopped,'
                ' relay_delayed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (ep.start, ep.end, ep.duration, len(ep.hits), ep.peak, quiet, relay_stopped, relay_delayed))
            db.executemany('INSERT INTO hits (ts, score, episode_id) VALUES (?, ?, ?)',
                           [(ts, score, cur.lastrowid) for ts, score in ep.hits])
            return cur.lastrowid

    def episodes(self, start: float, end: float) -> list[dict]:
        """Episodes overlapping [start, end], oldest first."""
        with self._db() as db:
            rows = db.execute('SELECT * FROM episodes WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts',
                              (start, end)).fetchall()
        return [dict(r) | {k: bool(r[k]) for k in ('quiet', 'relay_stopped', 'relay_delayed')} for r in rows]

    def stats(self, first: date, last: date) -> list[dict]:
        """Per local day, first..last inclusive: episode count and total barking seconds (by start time)."""
        start = datetime(first.year, first.month, first.day).timestamp()
        after = last + timedelta(days=1)
        end = datetime(after.year, after.month, after.day).timestamp()
        with self._db() as db:
            rows = db.execute('SELECT start_ts, duration_s FROM episodes WHERE start_ts >= ? AND start_ts < ?',
                              (start, end)).fetchall()
        days = {first + timedelta(days=i): [0, 0.0] for i in range((last - first).days + 1)}
        for r in rows:
            d = days[datetime.fromtimestamp(r['start_ts']).date()]
            d[0] += 1
            d[1] += r['duration_s']
        return [{'date': d.isoformat(), 'episodes': n, 'barking_s': s} for d, (n, s) in days.items()]

    def settings(self) -> dict[str, str]:
        """Dashboard settings, with defaults for anything not saved yet."""
        with self._db() as db:
            return DEFAULT_SETTINGS | {r['key']: r['value'] for r in db.execute('SELECT key, value FROM settings')}

    def set_settings(self, values: dict[str, str]) -> None:
        with self._db() as db:
            db.executemany('INSERT INTO settings (key, value) VALUES (?, ?)'
                           ' ON CONFLICT(key) DO UPDATE SET value = excluded.value', values.items())

    def add_code(self, name: str) -> str:
        """A new random 128-bit code for name; only its hash is kept. ValueError if name already has one."""
        code = secrets.token_urlsafe(16)
        try:
            with self._db() as db:
                db.execute('INSERT INTO access_codes (name, hash, created_at) VALUES (?, ?, ?)',
                           (name, _hash(code), time.time()))
        except sqlite3.IntegrityError:
            raise ValueError(f'{name} already has a code') from None
        return code

    def codes(self) -> list[dict]:
        """Names and creation times, oldest first (never the codes)."""
        with self._db() as db:
            return [dict(r) for r in db.execute('SELECT name, created_at FROM access_codes ORDER BY created_at')]

    def remove_code(self, name: str) -> bool:
        with self._db() as db:
            return db.execute('DELETE FROM access_codes WHERE name = ?', (name,)).rowcount > 0

    def code_ok(self, code: str) -> bool:
        with self._db() as db:
            return db.execute('SELECT 1 FROM access_codes WHERE hash = ?', (_hash(code),)).fetchone() is not None
