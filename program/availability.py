from dataclasses import dataclass
import sqlite3

from intake.alignment import BeatAlignment, align_beat
from program.assembly import ProgramFrame
from program.frame_store import read_frame
from session.catalog import Lesson, RehearsalError


@dataclass(frozen=True)
class BeatAvailability:
    frame: ProgramFrame | None
    alignment: BeatAlignment | None


def inspect_availability(db: sqlite3.Connection, lesson: Lesson, beat: int) -> BeatAvailability:
    if not lesson.cue.contains(beat):
        raise RehearsalError('invalid_beat')
    frame = read_frame(db, lesson.lesson_id, beat)
    if frame is not None:
        return BeatAvailability(frame, None)
    return BeatAvailability(None, align_beat(db, lesson, beat))
