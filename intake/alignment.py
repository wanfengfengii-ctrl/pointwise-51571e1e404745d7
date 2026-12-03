from dataclasses import dataclass
import sqlite3

from intake.source_ledger import CapturedSample, read_beat_samples
from session.catalog import Lesson


@dataclass(frozen=True)
class BeatAlignment:
    samples: tuple[CapturedSample, ...]
    missing_sources: tuple[str, ...]


def align_beat(db: sqlite3.Connection, lesson: Lesson, beat: int) -> BeatAlignment:
    samples = read_beat_samples(db, lesson.lesson_id, beat)
    order = lesson.cue.source_order()
    return BeatAlignment(
        tuple(samples[source] for source in order if source in samples),
        tuple(source for source in order if source not in samples),
    )
