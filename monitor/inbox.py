import json
import sqlite3

from program.assembly import ProgramFrame
from program.delivery import decode_frame, encode_frame
from session.audition import read_audition_convention
from session.catalog import RehearsalError, require_lesson, require_seat


def init_inbox(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS inbox (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            beat INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (lesson_id, seat_id, beat)
        )
    ''')


def read_received_frame(
    db: sqlite3.Connection, lesson_id: str, seat_id: str, beat: int,
) -> ProgramFrame | None:
    row = db.execute('''
        SELECT payload FROM inbox WHERE lesson_id = ? AND seat_id = ? AND beat = ?
    ''', (lesson_id, seat_id, beat)).fetchone()
    return None if row is None else decode_frame(json.loads(row[0]))


def read_received_beats(db: sqlite3.Connection, lesson_id: str, seat_id: str) -> tuple[int, ...]:
    rows = db.execute('''
        SELECT beat FROM inbox WHERE lesson_id = ? AND seat_id = ? ORDER BY beat
    ''', (lesson_id, seat_id))
    return tuple(row[0] for row in rows)


def accept_frame(db: sqlite3.Connection, lesson_id: str, seat_id: str, frame: ProgramFrame) -> ProgramFrame:
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        require_seat(lesson, seat_id)
        convention = read_audition_convention(db, lesson_id)
        if convention is not None and convention.contains(frame.beat):
            raise RehearsalError('audition_inbox_blocked', 409)
        if frame.lesson_id != lesson_id or not lesson.cue.contains(frame.beat):
            raise RehearsalError('frame_scope_mismatch')
        if tuple(item.source for item in frame.sources) != lesson.cue.source_order():
            raise RehearsalError('frame_sources_mismatch')
        original = read_received_frame(db, lesson_id, seat_id, frame.beat)
        if original is not None:
            if original != frame:
                raise RehearsalError('inbox_conflict', 409)
            return original
        db.execute('''
            INSERT INTO inbox (lesson_id, seat_id, beat, payload) VALUES (?, ?, ?, ?)
        ''', (lesson_id, seat_id, frame.beat, json.dumps(encode_frame(frame))))
        return frame
