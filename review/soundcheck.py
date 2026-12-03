from dataclasses import dataclass
import sqlite3

from monitor.inbox import read_received_beats
from monitor.receipts import FirstPlayReceipt, read_played_receipts
from review.coverage import SeatCoverage, calculate_coverage
from session.catalog import Lesson


@dataclass(frozen=True)
class SeatReview:
    seat_id: str
    played: tuple[FirstPlayReceipt, ...]
    coverage: SeatCoverage

    def to_dict(self) -> dict:
        return {
            'seat_id': self.seat_id,
            'played': [receipt.to_dict() for receipt in self.played],
            'missing_beats': list(self.coverage.missing_beats),
            'received_unplayed_beats': list(self.coverage.received_unplayed_beats),
        }

    @classmethod
    def from_dict(cls, data: dict) -> 'SeatReview':
        return cls(
            data['seat_id'], tuple(FirstPlayReceipt.from_dict(row) for row in data['played']),
            SeatCoverage(tuple(data['missing_beats']), tuple(data['received_unplayed_beats'])),
        )


def collect_seat_reviews(db: sqlite3.Connection, lesson: Lesson) -> tuple[SeatReview, ...]:
    reviews = []
    for seat_id in lesson.seats:
        played = read_played_receipts(db, lesson.lesson_id, seat_id)
        received = read_received_beats(db, lesson.lesson_id, seat_id)
        coverage = calculate_coverage(lesson.cue, tuple(receipt.beat for receipt in played), received)
        reviews.append(SeatReview(seat_id, played, coverage))
    return tuple(reviews)
