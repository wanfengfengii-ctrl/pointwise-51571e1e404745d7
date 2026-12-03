from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class ScriptDraft:
    script_id: str
    first_beat: int
    last_beat: int
    backing_samples: tuple[int, ...]


_SAMPLE_CATALOG = Path(__file__).resolve().parents[1] / 'data' / 'scripts.json'


def seed_scripts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS scripts (
            script_id TEXT PRIMARY KEY,
            first_beat INTEGER NOT NULL,
            last_beat INTEGER NOT NULL,
            backing_samples TEXT NOT NULL
        )
    ''')
    rows = json.loads(_SAMPLE_CATALOG.read_text(encoding='utf-8'))
    db.executemany('''
        INSERT INTO scripts (script_id, first_beat, last_beat, backing_samples)
        VALUES (?, ?, ?, ?) ON CONFLICT(script_id) DO NOTHING
    ''', (
        (row['script_id'], row['first_beat'], row['last_beat'],
         json.dumps(row['backing_samples']))
        for row in rows
    ))


def read_script(db: sqlite3.Connection, script_id: str) -> ScriptDraft | None:
    row = db.execute('''
        SELECT first_beat, last_beat, backing_samples
        FROM scripts WHERE script_id = ?
    ''', (script_id,)).fetchone()
    if row is None:
        return None
    first_beat, last_beat, backing_samples = row
    return ScriptDraft(script_id, first_beat, last_beat, tuple(json.loads(backing_samples)))
