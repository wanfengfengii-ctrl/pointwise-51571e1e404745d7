from dataclasses import asdict, dataclass
import sqlite3

from session.catalog import RehearsalError, require_id
from session.cue_sheet import CueSheet


@dataclass(frozen=True)
class CapturedSample:
    lesson_id: str
    beat: int
    source: str
    take: str
    sample: int

    def to_dict(self) -> dict:
        return asdict(self)


def validate_slot(cue: CueSheet, beat: int, take: str, sample: int) -> None:
    if not cue.contains(beat):
        raise RehearsalError('invalid_beat')
    require_id(take, 'take')
    if type(sample) is not int:
        raise RehearsalError('invalid_sample')


def init_samples(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS samples (
            lesson_id TEXT NOT NULL,
            beat INTEGER NOT NULL,
            source TEXT NOT NULL,
            take TEXT NOT NULL,
            sample TEXT NOT NULL,
            PRIMARY KEY (lesson_id, beat, source)
        )
    ''')


def read_sample(
    db: sqlite3.Connection, lesson_id: str, beat: int, source: str,
) -> CapturedSample | None:
    row = db.execute('''
        SELECT take, sample FROM samples WHERE lesson_id = ? AND beat = ? AND source = ?
    ''', (lesson_id, beat, source)).fetchone()
    if row is None:
        return None
    take, sample = row
    return CapturedSample(lesson_id, beat, source, take, int(sample))


def read_beat_samples(
    db: sqlite3.Connection, lesson_id: str, beat: int,
) -> dict[str, CapturedSample]:
    rows = db.execute('''
        SELECT source, take, sample FROM samples WHERE lesson_id = ? AND beat = ?
    ''', (lesson_id, beat))
    return {
        source: CapturedSample(lesson_id, beat, source, take, int(sample))
        for source, take, sample in rows
    }


def save_sample(db: sqlite3.Connection, item: CapturedSample) -> None:
    # Store the decimal representation so the sum and source values stay exact integers.
    db.execute('''
        INSERT INTO samples (lesson_id, beat, source, take, sample)
        VALUES (?, ?, ?, ?, ?)
    ''', (item.lesson_id, item.beat, item.source, item.take, str(item.sample)))
