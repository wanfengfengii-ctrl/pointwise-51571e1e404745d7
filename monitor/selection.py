import json
import sqlite3

from session.catalog import RehearsalError, require_id, require_lesson, require_seat
from session.cue_sheet import CueSheet


def init_selections(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS selections (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            muted TEXT NOT NULL,
            PRIMARY KEY (lesson_id, seat_id)
        )
    ''')


def read_selection(db: sqlite3.Connection, lesson_id: str, seat_id: str) -> tuple[str, ...]:
    row = db.execute('''
        SELECT muted FROM selections WHERE lesson_id = ? AND seat_id = ?
    ''', (lesson_id, seat_id)).fetchone()
    return () if row is None else tuple(json.loads(row[0]))


def set_selection(db: sqlite3.Connection, lesson_id: str, seat_id: str, muted: list[str]) -> tuple[str, ...]:
    if not isinstance(muted, list):
        raise RehearsalError('invalid_muted')
    selected = {require_id(name, 'muted') for name in muted}
    if len(selected) != len(muted):
        raise RehearsalError('duplicate_muted')
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        require_seat(lesson, seat_id)
        if not selected.issubset(lesson.cue.microphones):
            raise RehearsalError('unknown_microphone')
        ordered = tuple(name for name in lesson.cue.microphones if name in selected)
        db.execute('''
            INSERT INTO selections (lesson_id, seat_id, muted) VALUES (?, ?, ?)
            ON CONFLICT(lesson_id, seat_id) DO UPDATE SET muted = excluded.muted
        ''', (lesson_id, seat_id, json.dumps(ordered)))
        return ordered


def selected_sources(cue: CueSheet, muted: tuple[str, ...]) -> tuple[str, ...]:
    backing, *microphones = cue.source_order()
    return (backing, *(name for name in microphones if name not in muted))
