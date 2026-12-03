import sqlite3

from monitor.inbox import read_received_frame
from monitor.limiter import apply_gain_and_limit
from monitor.receipts import FirstPlayReceipt, append_receipt, lookup_receipt
from monitor.seat_state import advance_seat_state, read_seat_state
from monitor.selection import read_selection, selected_sources
from session.catalog import RehearsalError, require_id, require_lesson, require_seat


def _waiting(reason: str, next_beat: int | None) -> dict:
    return {'status': 'waiting', 'reason': reason, 'next_beat': next_beat}


def play(db: sqlite3.Connection, lesson_id: str, seat_id: str, beat: int, request_id: str) -> dict:
    require_id(request_id, 'request_id')
    if type(beat) is not int:
        raise RehearsalError('invalid_beat')
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        require_seat(lesson, seat_id)
        prior = lookup_receipt(db, lesson_id, seat_id, request_id)
        if prior is not None:
            if prior.beat != beat:
                raise RehearsalError('request_conflict', 409)
            return {'status': 'played', 'receipt': prior.to_dict()}
        if not lesson.cue.contains(beat):
            raise RehearsalError('invalid_beat')
        state = read_seat_state(db, lesson, seat_id)
        if state.next_beat != beat:
            return _waiting('out_of_order', state.next_beat)
        frame = read_received_frame(db, lesson_id, seat_id, beat)
        if frame is None:
            return _waiting('missing_frame', state.next_beat)
        muted = read_selection(db, lesson_id, seat_id)
        audible = selected_sources(lesson.cue, muted)
        included = tuple(item for item in frame.sources if item.source in audible)
        result = apply_gain_and_limit(sum(item.sample for item in included), state.gain_divisor)
        receipt = FirstPlayReceipt(
            lesson_id, seat_id, request_id, beat, beat - lesson.cue.first_beat + 1,
            frame.frame_id, result.sample, tuple((item.source, item.take) for item in included),
        )
        append_receipt(db, receipt)
        advance_seat_state(db, lesson, seat_id, beat, result.next_divisor)
        return {'status': 'played', 'receipt': receipt.to_dict()}
