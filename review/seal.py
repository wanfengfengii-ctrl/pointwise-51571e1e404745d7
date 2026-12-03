import sqlite3

from review.archive import ReviewSnapshot, find_review, save_review
from review.soundcheck import collect_seat_reviews
from session.catalog import RehearsalError, require_id, require_lesson


def create_review(db: sqlite3.Connection, lesson_id: str, review_id: str) -> ReviewSnapshot:
    require_id(lesson_id, 'lesson_id')
    require_id(review_id, 'review_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = find_review(db, review_id)
        if original is not None:
            if original.lesson_id != lesson_id:
                raise RehearsalError('review_conflict', 409)
            return original
        lesson = require_lesson(db, lesson_id)
        snapshot = ReviewSnapshot(review_id, lesson_id, collect_seat_reviews(db, lesson))
        save_review(db, snapshot)
        return snapshot
