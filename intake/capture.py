from dataclasses import dataclass
import sqlite3

from intake.alignment import align_beat
from intake.backing import validate_backing_sample
from intake.microphones import validate_microphone_sample
from intake.source_ledger import CapturedSample, read_sample, save_sample
from session.catalog import RehearsalError, require_lesson
from session.cue_sheet import BACKING


@dataclass(frozen=True)
class CaptureResult:
    capture: CapturedSample
    missing_sources: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            'status': 'captured',
            'capture': self.capture.to_dict(),
            'missing_sources': list(self.missing_sources),
        }


def capture_sample(
    db: sqlite3.Connection, lesson_id: str, beat: int, source: str, take: str, sample: int,
) -> CaptureResult:
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        if source == BACKING:
            item = validate_backing_sample(lesson, beat, source, take, sample)
        else:
            item = validate_microphone_sample(lesson, beat, source, take, sample)
        original = read_sample(db, lesson_id, beat, source)
        if original is None:
            save_sample(db, item)
        elif original.sample != item.sample:
            raise RehearsalError('sample_conflict', 409)
        else:
            item = original
        alignment = align_beat(db, lesson, beat)
        return CaptureResult(item, alignment.missing_sources)
