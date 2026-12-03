from intake.source_ledger import CapturedSample, validate_slot
from session.catalog import Lesson, RehearsalError


def validate_microphone_sample(
    lesson: Lesson, beat: int, source: str, take: str, sample: int,
) -> CapturedSample:
    if source not in lesson.cue.microphones:
        raise RehearsalError('unknown_source')
    validate_slot(lesson.cue, beat, take, sample)
    return CapturedSample(lesson.lesson_id, beat, source, take, sample)
