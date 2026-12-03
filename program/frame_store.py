import json
import sqlite3

from program.assembly import ProgramFrame
from program.delivery import decode_frame, encode_frame


def init_frames(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS frames (
            lesson_id TEXT NOT NULL,
            beat INTEGER NOT NULL,
            issue_order INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (lesson_id, beat),
            UNIQUE (lesson_id, issue_order)
        )
    ''')


def read_frame(db: sqlite3.Connection, lesson_id: str, beat: int) -> ProgramFrame | None:
    row = db.execute('''
        SELECT payload FROM frames WHERE lesson_id = ? AND beat = ?
    ''', (lesson_id, beat)).fetchone()
    return None if row is None else decode_frame(json.loads(row[0]))


def next_issue_order(db: sqlite3.Connection, lesson_id: str) -> int:
    row = db.execute('''
        SELECT COALESCE(MAX(issue_order), 0) FROM frames WHERE lesson_id = ?
    ''', (lesson_id,)).fetchone()
    return row[0] + 1


def save_frame(db: sqlite3.Connection, frame: ProgramFrame) -> None:
    db.execute('''
        INSERT INTO frames (lesson_id, beat, issue_order, payload) VALUES (?, ?, ?, ?)
    ''', (frame.lesson_id, frame.beat, frame.issue_order, json.dumps(encode_frame(frame))))
