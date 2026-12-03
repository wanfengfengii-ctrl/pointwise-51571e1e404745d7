"""Seat-side audition packets and continuous-version switch checks.

A seat receives one fixed whole-window packet per lesson and stores it
verbatim.  After the source desk is disconnected the seat can still play any
window beat with any frozen version.

Switch rule: a version may debut at beat ``b`` only when its continuous
trajectory, simulated from the seat's actual gain divisor at window entry,
produces exactly the samples this seat has already heard at every earlier
window beat.  The actual play at ``b`` then adopts that trajectory's finished
sample and post-beat divisor, so leaving the window continues from the last
post-state.
"""
import json
import sqlite3
from dataclasses import dataclass

from monitor.receipts import read_played_receipts
from session.audition import AuditionConvention, read_audition_convention
from session.catalog import RehearsalError, require_id, require_lesson, require_seat


def init_audition_delivery(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS audition_packets (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            audition_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (lesson_id, seat_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS audition_seat_progress (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            entry_divisor INTEGER NOT NULL CHECK (entry_divisor IN (1, 2)),
            PRIMARY KEY (lesson_id, seat_id)
        )
    ''')


def read_audition_packet(db: sqlite3.Connection, lesson_id: str, seat_id: str) -> dict | None:
    row = db.execute('''
        SELECT payload FROM audition_packets
        WHERE lesson_id = ? AND seat_id = ?
    ''', (lesson_id, seat_id)).fetchone()
    return None if row is None else json.loads(row[0])


def accept_audition_packet(
    db: sqlite3.Connection, lesson_id: str, seat_id: str, packet: object,
) -> dict:
    if not isinstance(packet, dict):
        raise RehearsalError('invalid_audition')
    audition_id = require_id(packet.get('audition_id'), 'audition_id')
    packet_lesson = require_id(packet.get('lesson_id'), 'lesson_id')
    if packet_lesson != lesson_id:
        raise RehearsalError('audition_scope_mismatch', 409)
    with db:
        db.execute('BEGIN IMMEDIATE')
        lesson = require_lesson(db, lesson_id)
        require_seat(lesson, seat_id)
        convention = read_audition_convention(db, lesson_id)
        if convention is None:
            raise RehearsalError('audition_not_enabled', 409)
        if packet.get('audition_id') != convention.audition_id:
            raise RehearsalError('audition_packet_mismatch', 409)
        original = read_audition_packet(db, lesson_id, seat_id)
        if original is not None:
            if original != packet:
                raise RehearsalError('audition_conflict', 409)
            return original
        db.execute('''
            INSERT INTO audition_packets (lesson_id, seat_id, audition_id, payload)
            VALUES (?, ?, ?, ?)
        ''', (lesson_id, seat_id, audition_id, json.dumps(packet, ensure_ascii=False)))
        return packet


def audition_window_beats_if_received(
    db: sqlite3.Connection, lesson_id: str, seat_id: str,
    convention: AuditionConvention | None,
) -> tuple[int, ...]:
    if convention is None:
        return ()
    packet = read_audition_packet(db, lesson_id, seat_id)
    if packet is None:
        return ()
    return tuple(range(convention.first_beat, convention.last_beat + 1))


def _read_entry_divisor(db: sqlite3.Connection, lesson_id: str, seat_id: str) -> int | None:
    row = db.execute('''
        SELECT entry_divisor FROM audition_seat_progress
        WHERE lesson_id = ? AND seat_id = ?
    ''', (lesson_id, seat_id)).fetchone()
    return None if row is None else int(row[0])


def _save_entry_divisor(db: sqlite3.Connection, lesson_id: str, seat_id: str, divisor: int) -> None:
    db.execute('''
        INSERT INTO audition_seat_progress (lesson_id, seat_id, entry_divisor)
        VALUES (?, ?, ?)
        ON CONFLICT(lesson_id, seat_id) DO UPDATE SET entry_divisor = excluded.entry_divisor
    ''', (lesson_id, seat_id, divisor))


@dataclass(frozen=True)
class AuditionDecision:
    audition_id: str
    version_id: str
    sample: int
    next_divisor: int
    provenance: tuple[tuple[str, str], ...]


def _path_entry(packet: dict, version_id: str, entry_divisor: int, beat: int) -> dict:
    try:
        path = packet['versions'][version_id]['paths'][str(entry_divisor)]
    except (KeyError, TypeError) as exc:
        raise RehearsalError('invalid_audition_packet', 409) from exc
    for entry in path:
        if entry.get('beat') == beat:
            return entry
    raise RehearsalError('invalid_audition_packet', 409)


def resolve_audition_play(
    db: sqlite3.Connection, lesson: object, seat_id: str, beat: int,
    version_id: str, current_divisor: int,
) -> AuditionDecision:
    """Validate the switch prefix and return this beat's finished play result."""
    convention = read_audition_convention(db, lesson.lesson_id)
    if convention is None or not convention.contains(beat):
        raise RehearsalError('audition_not_enabled', 409)
    version = convention.version(version_id)
    if version is None:
        raise RehearsalError('unknown_version', 400)
    packet = read_audition_packet(db, lesson.lesson_id, seat_id)
    if packet is None:
        raise RehearsalError('audition_not_received', 409)

    entry_divisor = _read_entry_divisor(db, lesson.lesson_id, seat_id)
    if entry_divisor is None:
        # First window play for this seat: the current seat gain is the real
        # entry gain into the window.  Persist it for every later switch.
        entry_divisor = current_divisor
        _save_entry_divisor(db, lesson.lesson_id, seat_id, entry_divisor)

    actual_samples = {
        receipt.beat: receipt.sample
        for receipt in read_played_receipts(db, lesson.lesson_id, seat_id)
    }
    for prior_beat in range(convention.first_beat, beat):
        path_row = _path_entry(packet, version_id, entry_divisor, prior_beat)
        heard = actual_samples.get(prior_beat)
        if heard is None or heard != path_row['sample']:
            raise RehearsalError('audition_switch_conflict', 409)

    current = _path_entry(packet, version_id, entry_divisor, beat)
    provenance = tuple(
        (item['source'], item['take']) for item in current['sources']
    )
    return AuditionDecision(
        audition_id=packet['audition_id'],
        version_id=version_id,
        sample=int(current['sample']),
        next_divisor=int(current['next_divisor']),
        provenance=provenance,
    )
