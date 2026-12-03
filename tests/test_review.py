import unittest

from tests.rehearsal import Rehearsal


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def _offline_duet(self):
        room = self.room
        frames = room.stage_duet()
        for seat in ('A', 'B'):
            for frame in frames:
                room.receive(seat, frame).ok()
        room.open_lesson(lesson_id='other-class', seats=('D',))
        room.disconnect_source()
        room.mute('B', ['mic-a']).ok()
        a = [room.play('A', beat).ok()['receipt'] for beat in (1, 2)]
        b = room.play('B', 1).ok()['receipt']
        return a, b

    def test_actual_playback_and_missing_beats(self):
        room = self.room
        a, b = self._offline_duet()
        room.mute('A', ['mic-a', 'mic-b']).ok()
        report = room.review('class-report').ok()
        self.assertEqual(report['lesson_id'], 'class-1')
        self.assertEqual(report['seats'], [
            {'seat_id': 'A', 'played': a, 'missing_beats': [], 'received_unplayed_beats': []},
            {'seat_id': 'B', 'played': [b], 'missing_beats': [2], 'received_unplayed_beats': [2]},
        ])
        self.assertEqual([row['sample'] for row in a], [100, 40])
        self.assertEqual([row['play_order'] for row in a], [1, 2])
        self.assertEqual(b['sample'], 90)
        self.assertEqual(b['provenance'][0], {'source': 'backing', 'take': 'duet-backing-1'})
        self.assertEqual(room.read_review('class-report').ok(), report)
        self.assertEqual(room.review('class-report').ok(), report)

    def test_immutable_snapshot_and_archive_reopen(self):
        room = self.room
        _, first = self._offline_duet()
        old = room.review('old').ok()
        self.assertEqual(old['seats'][1]['missing_beats'], [2])
        second = room.play('B', 2).ok()['receipt']
        self.assertEqual(second['sample'], 80)
        room.reopen_monitor()
        self.assertEqual(room.read_review('old').ok(), old)
        self.assertEqual(room.review('old').ok(), old)
        self.assertEqual(room.review('new').ok()['seats'][1], {
            'seat_id': 'B', 'played': [first, second], 'missing_beats': [], 'received_unplayed_beats': [],
        })
        self.assertEqual(room.read_review('old').ok(), old)

    def test_scope_conflict_and_unknown_review(self):
        room = self.room
        self._offline_duet()
        original = room.review('shared').ok()
        conflict = room.review('shared', lesson_id='other-class')
        self.assertEqual((conflict.status, conflict.data), (409, {'error': 'review_conflict'}))
        unknown_lesson = room.review('unused', lesson_id='absent')
        self.assertEqual((unknown_lesson.status, unknown_lesson.data), (404, {'error': 'unknown_lesson'}))
        unknown_review = room.read_review('unused')
        self.assertEqual((unknown_review.status, unknown_review.data), (404, {'error': 'unknown_review'}))
        self.assertEqual(room.read_review('shared').ok(), original)

    def test_unreceived_and_received_unplayed_remain_distinct(self):
        room = self.room
        _, second = room.stage_duet()
        room.receive('B', second).ok()
        room.disconnect_source()
        report = room.review('attendance').ok()
        self.assertEqual(report['seats'], [
            {'seat_id': 'A', 'played': [], 'missing_beats': [1, 2], 'received_unplayed_beats': []},
            {'seat_id': 'B', 'played': [], 'missing_beats': [1, 2], 'received_unplayed_beats': [2]},
        ])
