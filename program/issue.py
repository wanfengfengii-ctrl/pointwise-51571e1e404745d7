import sqlite3

from program.assembly import ProgramFrame, assemble_frame
from program.availability import inspect_availability
from program.frame_store import next_issue_order, save_frame
from session.audition import read_audition_convention
from session.catalog import RehearsalError, require_lesson


def issue_frame(
    db: sqlite3.Connection, lesson_id: str, beat: int,
) -> ProgramFrame | tuple[str, ...]:
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        convention = read_audition_convention(db, lesson_id)
        if convention is not None and convention.contains(beat):
            raise RehearsalError('audition_frame_blocked', 409)
        available = inspect_availability(db, lesson, beat)
        if available.frame is not None:
            return available.frame
        alignment = available.alignment
        if alignment.missing_sources:
            return alignment.missing_sources
        order = next_issue_order(db, lesson_id)
        frame = assemble_frame(lesson, beat, order, alignment)
        save_frame(db, frame)
        return frame
