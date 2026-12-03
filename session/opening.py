import sqlite3

from session.audition import (
    parse_audition_spec, read_audition_convention, save_audition_convention,
)
from session.catalog import Lesson, RehearsalError, read_lesson, require_id, save_lesson
from session.cue_sheet import BACKING, compile_cue_sheet
from session.script import read_script


def _names(items: object, field: str) -> tuple[str, ...]:
    if not isinstance(items, list) or not items:
        raise RehearsalError(f'invalid_{field}')
    names = tuple(require_id(item, field) for item in items)
    if len(set(names)) != len(names):
        raise RehearsalError(f'duplicate_{field}')
    return names


def open_lesson(
    db: sqlite3.Connection, lesson_id: str, script_id: str,
    microphones: list[str], seats: list[str], *,
    audition_spec: object = None, publish_to_desk: bool = False,
) -> Lesson:
    lesson_id = require_id(lesson_id, 'lesson_id')
    script_id = require_id(script_id, 'script_id')
    microphone_names = _names(microphones, 'microphones')
    seat_names = _names(seats, 'seats')
    if len(microphone_names) != 2 or BACKING in microphone_names:
        raise RehearsalError('invalid_microphones')
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = read_lesson(db, lesson_id)
        if original is not None:
            if (original.script_id, original.cue.microphones, original.seats) != (
                script_id, microphone_names, seat_names,
            ):
                raise RehearsalError('lesson_conflict', 409)
            submitted_audition = parse_audition_spec(audition_spec, original.cue, lesson_id)
            stored_audition = read_audition_convention(db, lesson_id)
            submitted_key = submitted_audition.canonical() if submitted_audition is not None else None
            stored_key = stored_audition.canonical() if stored_audition is not None else None
            if submitted_key != stored_key:
                raise RehearsalError('lesson_conflict', 409)
            return original
        draft = read_script(db, script_id)
        if draft is None:
            raise RehearsalError('unknown_script', 404)
        try:
            cue = compile_cue_sheet(draft, microphone_names)
        except ValueError as exc:
            raise RehearsalError('invalid_cue_sheet') from exc
        audition = parse_audition_spec(audition_spec, cue, lesson_id)
        lesson = Lesson(lesson_id, script_id, cue, seat_names)
        save_lesson(db, lesson)
        if audition is not None:
            save_audition_convention(db, audition)
        if publish_to_desk:
            save_lesson(db, lesson, schema='desk')
            if audition is not None:
                save_audition_convention(db, audition, schema='desk')
        return lesson
