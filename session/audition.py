"""Frozen audition windows and the fixed per-lesson audition delivery.

An audition opening freezes a continuous window of at least two beats and
exactly two distinct mute choices.  Both choices keep the backing track; only
microphone names may be muted.

The source desk collects ordinary formal samples as usual.  Once every formal
slot of every window beat is captured, ``read_audition_delivery`` builds one
fixed packet per lesson.  The packet carries only the finished (post-limiter)
values of the two frozen listening methods along continuous trajectories for
either possible seat entry gain, plus the source/take references needed for
provenance and the post-beat gain state used to continue after the window.
It never carries per-track amplitudes or pre-clip mixed sums.
"""
from dataclasses import dataclass
import json
import sqlite3

from intake.alignment import align_beat
from intake.source_ledger import read_beat_samples
from monitor.limiter import apply_gain_and_limit
from session.catalog import Lesson, RehearsalError, require_id, require_lesson
from session.cue_sheet import BACKING, CueSheet


AUDITION_TABLE = 'audition_conventions'
ENTRY_DIVISORS = (1, 2)


@dataclass(frozen=True)
class AuditionVersion:
    version_id: str
    muted: tuple[str, ...]

    def to_spec(self) -> dict:
        return {'version_id': self.version_id, 'muted': list(self.muted)}


@dataclass(frozen=True)
class AuditionConvention:
    lesson_id: str
    audition_id: str
    first_beat: int
    last_beat: int
    versions: tuple[AuditionVersion, ...]

    def contains(self, beat: object) -> bool:
        return type(beat) is int and self.first_beat <= beat <= self.last_beat

    def version(self, version_id: object) -> AuditionVersion | None:
        if not isinstance(version_id, str):
            return None
        for version in self.versions:
            if version.version_id == version_id:
                return version
        return None

    def opening_view(self) -> dict:
        """The fixed convention echoed by ``POST /lessons``."""
        return {
            'audition_id': self.audition_id,
            'first_beat': self.first_beat,
            'last_beat': self.last_beat,
            'versions': {version.version_id: list(version.muted) for version in self.versions},
        }

    def canonical(self) -> tuple:
        return (
            self.first_beat,
            self.last_beat,
            tuple(sorted((version.version_id, version.muted) for version in self.versions)),
        )


def init_audition_conventions(db: sqlite3.Connection) -> None:
    db.execute(f'''
        CREATE TABLE IF NOT EXISTS {AUDITION_TABLE} (
            lesson_id TEXT PRIMARY KEY,
            audition_id TEXT NOT NULL,
            first_beat INTEGER NOT NULL,
            last_beat INTEGER NOT NULL,
            versions TEXT NOT NULL
        )
    ''')


def _validate_mute_list(value: object, cue: CueSheet) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise RehearsalError('invalid_audition_muted')
    names = []
    seen = set()
    for item in value:
        name = require_id(item, 'muted')
        if name in seen:
            raise RehearsalError('duplicate_muted')
        seen.add(name)
        if name not in cue.microphones:
            raise RehearsalError('unknown_microphone')
        names.append(name)
    # Report the mute set in the fixed cue source order.
    return tuple(name for name in cue.microphones if name in seen)


def parse_audition_spec(spec: object, cue: CueSheet, lesson_id: str) -> AuditionConvention | None:
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise RehearsalError('invalid_audition')
    if set(spec.keys()) != {'first_beat', 'last_beat', 'versions'}:
        raise RehearsalError('invalid_audition')
    first = spec['first_beat']
    last = spec['last_beat']
    if type(first) is not int or type(last) is not int:
        raise RehearsalError('invalid_audition_window')
    if not (cue.first_beat <= first <= last <= cue.last_beat):
        raise RehearsalError('invalid_audition_window')
    if last - first + 1 < 2:
        raise RehearsalError('invalid_audition_window')
    raw_versions = spec['versions']
    if not isinstance(raw_versions, dict) or len(raw_versions) != 2:
        raise RehearsalError('invalid_audition_versions')
    versions = []
    mute_sets = []
    for version_id, muted in raw_versions.items():
        if not isinstance(version_id, str) or not version_id.strip():
            raise RehearsalError('invalid_audition_version')
        ordered_muted = _validate_mute_list(muted, cue)
        versions.append(AuditionVersion(version_id, ordered_muted))
        mute_sets.append(frozenset(ordered_muted))
    if mute_sets[0] == mute_sets[1]:
        raise RehearsalError('audition_versions_conflict')
    audition_id = f'{lesson_id}:audition'
    return AuditionConvention(lesson_id, audition_id, first, last, tuple(versions))


def save_audition_convention(
    db: sqlite3.Connection, convention: AuditionConvention, *, schema: str = 'main',
) -> None:
    if schema not in {'main', 'desk'}:
        raise ValueError('unknown catalog database')
    db.execute(f'''
        INSERT INTO {schema}.{AUDITION_TABLE}
            (lesson_id, audition_id, first_beat, last_beat, versions)
        VALUES (?, ?, ?, ?, ?)
    ''', (
        convention.lesson_id, convention.audition_id,
        convention.first_beat, convention.last_beat,
        json.dumps({v.version_id: list(v.muted) for v in convention.versions}, ensure_ascii=False),
    ))


def read_audition_convention(db: sqlite3.Connection, lesson_id: str) -> AuditionConvention | None:
    row = db.execute(f'''
        SELECT audition_id, first_beat, last_beat, versions
        FROM {AUDITION_TABLE} WHERE lesson_id = ?
    ''', (lesson_id,)).fetchone()
    if row is None:
        return None
    audition_id, first, last, versions_text = row
    raw_versions = json.loads(versions_text)
    versions = tuple(
        AuditionVersion(version_id, tuple(muted))
        for version_id, muted in raw_versions.items()
    )
    return AuditionConvention(lesson_id, audition_id, first, last, versions)


def _audible_sources(cue: CueSheet, muted: tuple[str, ...]) -> tuple[str, ...]:
    return (BACKING, *(name for name in cue.microphones if name not in muted))


def _simulate_path(
    beat_samples: dict[int, dict], cue: CueSheet, convention: AuditionConvention,
    version: AuditionVersion, entry_divisor: int,
) -> list[dict]:
    """Continuous finished trajectory for one version from one entry gain."""
    audible = _audible_sources(cue, version.muted)
    divisor = entry_divisor
    path = []
    for beat in range(convention.first_beat, convention.last_beat + 1):
        samples = beat_samples[beat]
        total = sum(samples[source].sample for source in audible)
        result = apply_gain_and_limit(total, divisor)
        path.append({
            'beat': beat,
            'sample': result.sample,
            'next_divisor': result.next_divisor,
            'sources': [
                {'source': source, 'take': samples[source].take}
                for source in audible
            ],
        })
        divisor = result.next_divisor
    return path


def build_audition_packet(
    db: sqlite3.Connection, lesson: Lesson, convention: AuditionConvention,
) -> dict:
    beat_samples = {
        beat: read_beat_samples(db, lesson.lesson_id, beat)
        for beat in range(convention.first_beat, convention.last_beat + 1)
    }
    versions = {}
    for version in convention.versions:
        versions[version.version_id] = {
            'muted': list(version.muted),
            'paths': {
                str(entry_divisor): _simulate_path(
                    beat_samples, lesson.cue, convention, version, entry_divisor,
                )
                for entry_divisor in ENTRY_DIVISORS
            },
        }
    return {
        'audition_id': convention.audition_id,
        'lesson_id': convention.lesson_id,
        'first_beat': convention.first_beat,
        'last_beat': convention.last_beat,
        'versions': versions,
    }


def audition_window_missing_sources(
    db: sqlite3.Connection, lesson: Lesson, convention: AuditionConvention,
) -> tuple[str, ...]:
    missing = []
    for beat in range(convention.first_beat, convention.last_beat + 1):
        alignment = align_beat(db, lesson, beat)
        for source in alignment.missing_sources:
            missing.append(f'{beat}:{source}')
    return tuple(missing)


def read_audition_delivery(db: sqlite3.Connection, lesson_id: str) -> dict:
    """Source desk endpoint payload: waiting until the whole window is sampled."""
    lesson = require_lesson(db, lesson_id)
    convention = read_audition_convention(db, lesson.lesson_id)
    if convention is None:
        raise RehearsalError('unknown_audition', 404)
    missing = audition_window_missing_sources(db, lesson, convention)
    if missing:
        return {'status': 'waiting', 'missing_sources': list(missing)}
    packet = build_audition_packet(db, lesson, convention)
    return {'status': 'ready', 'audition': packet}
