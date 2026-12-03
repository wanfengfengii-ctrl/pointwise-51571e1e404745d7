from dataclasses import dataclass
import json
import sqlite3

from review.soundcheck import SeatReview
from session.catalog import RehearsalError, require_id


@dataclass(frozen=True)
class ReviewSnapshot:
    review_id: str
    lesson_id: str
    seats: tuple[SeatReview, ...]

    def to_dict(self) -> dict:
        return {
            'review_id': self.review_id,
            'lesson_id': self.lesson_id,
            'seats': [seat.to_dict() for seat in self.seats],
        }


def init_review_archive(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS reviews (
            review_id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            payload TEXT NOT NULL
        )
    ''')


def find_review(db: sqlite3.Connection, review_id: str) -> ReviewSnapshot | None:
    row = db.execute('''
        SELECT lesson_id, payload FROM reviews WHERE review_id = ?
    ''', (review_id,)).fetchone()
    if row is None:
        return None
    lesson_id, payload = row
    seats = tuple(SeatReview.from_dict(item) for item in json.loads(payload))
    return ReviewSnapshot(review_id, lesson_id, seats)


def save_review(db: sqlite3.Connection, snapshot: ReviewSnapshot) -> None:
    db.execute('''
        INSERT INTO reviews (review_id, lesson_id, payload) VALUES (?, ?, ?)
    ''', (snapshot.review_id, snapshot.lesson_id,
          json.dumps([seat.to_dict() for seat in snapshot.seats])))


def read_review(db: sqlite3.Connection, review_id: str) -> ReviewSnapshot:
    original = find_review(db, require_id(review_id, 'review_id'))
    if original is None:
        raise RehearsalError('unknown_review', 404)
    return original
