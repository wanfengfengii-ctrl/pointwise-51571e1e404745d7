from dataclasses import dataclass
import json
import sqlite3

from session.cue_sheet import CueSheet


class RehearsalError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


def require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RehearsalError(f'invalid_{field}')
    return value


@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    script_id: str
    cue: CueSheet
    seats: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            'lesson_id': self.lesson_id,
            'script_id': self.script_id,
            'first_beat': self.cue.first_beat,
            'last_beat': self.cue.last_beat,
            'backing': self.cue.source_order()[0],
            'microphones': list(self.cue.microphones),
            'seats': list(self.seats),
        }


def init_lessons(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS lessons (
            lesson_id TEXT PRIMARY KEY,
            script_id TEXT NOT NULL,
            first_beat INTEGER NOT NULL,
            last_beat INTEGER NOT NULL,
            microphones TEXT NOT NULL,
            seats TEXT NOT NULL
        )
    ''')


def read_lesson(db: sqlite3.Connection, lesson_id: str) -> Lesson | None:
    row = db.execute('''
        SELECT script_id, first_beat, last_beat, microphones, seats
        FROM lessons WHERE lesson_id = ?
    ''', (lesson_id,)).fetchone()
    if row is None:
        return None
    script_id, first, last, microphones, seats = row
    cue = CueSheet(first, last, tuple(json.loads(microphones)))
    return Lesson(lesson_id, script_id, cue, tuple(json.loads(seats)))


def save_lesson(db: sqlite3.Connection, lesson: Lesson, *, schema: str = 'main') -> None:
    if schema not in {'main', 'desk'}:
        raise ValueError('unknown catalog database')
    db.execute(f'''
        INSERT INTO {schema}.lessons
            (lesson_id, script_id, first_beat, last_beat, microphones, seats)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        lesson.lesson_id, lesson.script_id, lesson.cue.first_beat,
        lesson.cue.last_beat, json.dumps(lesson.cue.microphones), json.dumps(lesson.seats),
    ))


def require_lesson(db: sqlite3.Connection, lesson_id: object) -> Lesson:
    lesson = read_lesson(db, require_id(lesson_id, 'lesson_id'))
    if lesson is None:
        raise RehearsalError('unknown_lesson', 404)
    return lesson


def require_seat(lesson: Lesson, seat_id: object) -> str:
    seat = require_id(seat_id, 'seat_id')
    if seat not in lesson.seats:
        raise RehearsalError('unknown_seat', 404)
    return seat
