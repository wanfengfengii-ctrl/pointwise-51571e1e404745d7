from dataclasses import dataclass
import json
import sqlite3


@dataclass(frozen=True)
class FirstPlayReceipt:
    lesson_id: str
    seat_id: str
    request_id: str
    beat: int
    play_order: int
    frame_id: str
    sample: int
    provenance: tuple[tuple[str, str], ...]
    audition_id: str | None = None
    version_id: str | None = None

    def to_dict(self) -> dict:
        result = {
            'lesson_id': self.lesson_id,
            'seat_id': self.seat_id,
            'request_id': self.request_id,
            'beat': self.beat,
            'play_order': self.play_order,
            'frame_id': self.frame_id,
            'sample': self.sample,
            'selected_sources': [source for source, _ in self.provenance],
            'provenance': [{'source': source, 'take': take} for source, take in self.provenance],
        }
        if self.audition_id is not None:
            result['audition_id'] = self.audition_id
            result['version_id'] = self.version_id
        return result

    @classmethod
    def from_dict(cls, payload: dict) -> 'FirstPlayReceipt':
        return cls(
            payload['lesson_id'], payload['seat_id'], payload['request_id'],
            payload['beat'], payload['play_order'], payload['frame_id'], payload['sample'],
            tuple((item['source'], item['take']) for item in payload['provenance']),
            payload.get('audition_id'), payload.get('version_id'),
        )


def init_receipts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS first_plays (
            lesson_id TEXT NOT NULL,
            seat_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            beat INTEGER NOT NULL,
            play_order INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (lesson_id, seat_id, request_id),
            UNIQUE (lesson_id, seat_id, beat),
            UNIQUE (lesson_id, seat_id, play_order)
        )
    ''')


def lookup_receipt(
    db: sqlite3.Connection, lesson_id: str, seat_id: str, request_id: str,
) -> FirstPlayReceipt | None:
    row = db.execute('''
        SELECT payload FROM first_plays WHERE lesson_id = ? AND seat_id = ? AND request_id = ?
    ''', (lesson_id, seat_id, request_id)).fetchone()
    return None if row is None else FirstPlayReceipt.from_dict(json.loads(row[0]))


def append_receipt(db: sqlite3.Connection, receipt: FirstPlayReceipt) -> None:
    db.execute('''
        INSERT INTO first_plays (lesson_id, seat_id, request_id, beat, play_order, payload)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        receipt.lesson_id, receipt.seat_id, receipt.request_id, receipt.beat,
        receipt.play_order, json.dumps(receipt.to_dict()),
    ))


def read_played_receipts(
    db: sqlite3.Connection, lesson_id: str, seat_id: str,
) -> tuple[FirstPlayReceipt, ...]:
    rows = db.execute('''
        SELECT payload FROM first_plays
        WHERE lesson_id = ? AND seat_id = ? ORDER BY play_order
    ''', (lesson_id, seat_id))
    return tuple(FirstPlayReceipt.from_dict(json.loads(row[0])) for row in rows)
