from dataclasses import dataclass
import sqlite3

from session.catalog import Lesson


@dataclass(frozen=True)
class SeatPlaybackState:
    next_beat: int | None
    gain_divisor: int


def init_seat_state(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS seat_state (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            next_beat INTEGER,
            gain_divisor INTEGER NOT NULL CHECK (gain_divisor IN (1, 2)),
            PRIMARY KEY (lesson_id, seat_id)
        )
    ''')


def read_seat_state(db: sqlite3.Connection, lesson: Lesson, seat_id: str) -> SeatPlaybackState:
    row = db.execute('''
        SELECT next_beat, gain_divisor FROM seat_state WHERE lesson_id = ? AND seat_id = ?
    ''', (lesson.lesson_id, seat_id)).fetchone()
    if row is None:
        return SeatPlaybackState(lesson.cue.first_beat, 1)
    return SeatPlaybackState(*row)


def advance_seat_state(
    db: sqlite3.Connection, lesson: Lesson, seat_id: str, played_beat: int, next_divisor: int,
) -> None:
    next_beat = played_beat + 1 if played_beat < lesson.cue.last_beat else None
    db.execute('''
        INSERT INTO seat_state (lesson_id, seat_id, next_beat, gain_divisor)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(lesson_id, seat_id) DO UPDATE
        SET next_beat = excluded.next_beat, gain_divisor = excluded.gain_divisor
    ''', (lesson.lesson_id, seat_id, next_beat, next_divisor))
