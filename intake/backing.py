import sqlite3

from intake.source_ledger import CapturedSample, validate_slot
from session.catalog import Lesson, RehearsalError, require_lesson
from session.cue_sheet import BACKING
from session.script import read_script


def prepare_backing_submissions(db: sqlite3.Connection, lesson_id: str) -> list[CapturedSample]:
    lesson = require_lesson(db, lesson_id)
    draft = read_script(db, lesson.script_id)
    if (draft is None or draft.first_beat != lesson.cue.first_beat
            or draft.last_beat != lesson.cue.last_beat
            or len(draft.backing_samples) != lesson.cue.last_beat - lesson.cue.first_beat + 1):
        raise RehearsalError('backing_span_conflict', 409)
    return [
        validate_backing_sample(lesson, beat, BACKING, f'{lesson.script_id}-backing-{beat}', sample)
        for beat, sample in enumerate(draft.backing_samples, start=draft.first_beat)
    ]


def validate_backing_sample(
    lesson: Lesson, beat: int, source: str, take: str, sample: int,
) -> CapturedSample:
    if source != BACKING:
        raise RehearsalError('unknown_source')
    validate_slot(lesson.cue, beat, take, sample)
    return CapturedSample(lesson.lesson_id, beat, source, take, sample)
