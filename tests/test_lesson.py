from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import unittest

from tests.rehearsal import Rehearsal


class LessonTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def test_open_align_and_issue(self):
        room = self.room
        lesson = room.open_lesson('pickup')
        self.assertEqual((lesson['first_beat'], lesson['last_beat']), (7, 8))
        self.assertEqual(lesson['microphones'], ['mic-a', 'mic-b'])
        self.assertEqual(lesson['seats'], ['A', 'B'])
        self.assertEqual(room.open_lesson('pickup'), lesson)
        conflict = room.source.call('POST', '/lessons', lesson_id='class-1', script_id='pickup',
                                    microphones=['mic-b', 'mic-a'], seats=['A', 'B'])
        self.assertEqual((conflict.status, conflict.data), (409, {'error': 'lesson_conflict'}))
        backing = room.backing()
        self.assertEqual([(row['beat'], row['sample']) for row in backing], [(7, 20), (8, 18)])
        room.submit_backing()
        room.capture(7, 'mic-a', 6).ok()
        ready = room.capture(7, 'mic-b', -5).ok()
        self.assertEqual(ready['missing_sources'], [])
        first = room.frame(7)
        self.assertEqual(first['status'], 'ready')
        self.assertEqual(first['frame'], {
            'lesson_id': 'class-1', 'beat': 7, 'frame_id': 'class-1:7', 'issue_order': 1,
            'sources': [
                {'source': 'backing', 'take': 'pickup-backing-7', 'sample': 20},
                {'source': 'mic-a', 'take': 'mic-a-7', 'sample': 6},
                {'source': 'mic-b', 'take': 'mic-b-7', 'sample': -5},
            ],
        })
        self.assertEqual(room.frame(7), first)
        self.assertEqual(room.frame(8)['missing_sources'], ['mic-a', 'mic-b'])
        self.assertEqual(room.capture(6, 'mic-a', 1).status, 400)
        self.assertEqual(room.receive('A', first['frame']).ok()['frame'], first['frame'])
        self.assertEqual(room.play('A', 7).ok()['receipt']['sample'], 21)

    def test_reinitialize_preserves_open_lesson_capture_and_frame(self):
        room = self.room
        first, second = room.stage_duet()
        lesson = room.open_lesson()
        with closing(sqlite3.connect(room.source_db)) as db, db:
            db.execute('UPDATE scripts SET backing_samples = ? WHERE script_id = ?',
                       (json.dumps([7, 80]), 'duet'))
        room.initialize()
        self.assertEqual(room.backing()[0]['sample'], 7)
        self.assertEqual(room.open_lesson(), lesson)
        self.assertEqual(room.frame(1)['frame'], first)
        self.assertEqual(room.frame(2)['frame'], second)
        self.assertEqual(room.capture(1, 'backing', 90, 'new-take').ok()['capture']['take'], 'duet-backing-1')
        self.assertEqual(room.capture(1, 'backing', 7).status, 409)
        self.assertEqual(room.capture(3, 'mic-a', 1).data, {'error': 'invalid_beat'})
        self.assertEqual(room.receive('B', first).ok()['frame'], first)

    def test_missing_is_not_silence(self):
        room = self.room
        room.open_lesson()
        room.submit_backing()
        self.assertEqual(room.capture(1, 'mic-a', 6).ok()['missing_sources'], ['mic-b'])
        self.assertEqual(room.frame(1), {'status': 'waiting', 'missing_sources': ['mic-b']})
        self.assertEqual(room.capture(1, 'other', 0).data, {'error': 'unknown_source'})
        self.assertEqual(room.capture(1, 'mic-b', False).data, {'error': 'invalid_sample'})
        self.assertEqual(room.frame(1), {'status': 'waiting', 'missing_sources': ['mic-b']})
        self.assertEqual(room.capture(1, 'mic-b', 0, 'quiet-take').ok()['missing_sources'], [])
        result = room.frame(1)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['frame']['issue_order'], 1)
        self.assertEqual(result['frame']['sources'][2], {'source': 'mic-b', 'take': 'quiet-take', 'sample': 0})

    def test_conflicting_capture(self):
        room = self.room
        room.open_lesson()
        room.submit_backing()
        original = room.capture(1, 'mic-a', 6, 'original').ok()
        self.assertEqual(room.capture(1, 'mic-a', 6, 'original').ok(), original)
        self.assertEqual(room.capture(1, 'mic-a', 6, 'later').ok(), original)
        rejected = room.capture(1, 'mic-a', 7, 'original')
        self.assertEqual((rejected.status, rejected.data), (409, {'error': 'sample_conflict'}))
        self.assertEqual(room.frame(1)['missing_sources'], ['mic-b'])
        room.capture(1, 'mic-b', 0).ok()
        frame = room.frame(1)['frame']
        self.assertEqual(frame['sources'][1], {'source': 'mic-a', 'take': 'original', 'sample': 6})
        room.receive('A', frame).ok()
        heard = room.play('A', 1).ok()['receipt']
        self.assertEqual(heard['sample'], 96)
        self.assertEqual(heard['provenance'][1], {'source': 'mic-a', 'take': 'original'})

    def test_concurrent_first_issue_reuses_identity(self):
        room = self.room
        room.open_lesson()
        room.submit_backing()
        for beat in (1, 2):
            room.capture(beat, 'mic-a', 0).ok()
            room.capture(beat, 'mic-b', 0).ok()
        with ThreadPoolExecutor(max_workers=4) as callers:
            deliveries = list(callers.map(room.frame, [2, 2, 2, 2]))
        self.assertEqual(deliveries[0]['status'], 'ready')
        self.assertTrue(all(row == deliveries[0] for row in deliveries))
        self.assertEqual(deliveries[0]['frame']['issue_order'], 1)
        self.assertEqual(room.frame(1)['frame']['issue_order'], 2)

    def test_unknown_script_and_invalid_span_leave_no_lesson(self):
        room = self.room
        with closing(sqlite3.connect(room.source_db)) as db, db:
            db.execute('INSERT INTO scripts VALUES (?, ?, ?, ?)', ('bad', 3, 2, '[]'))
        parameters = {'lesson_id': 'class-1', 'microphones': ['mic-a', 'mic-b'], 'seats': ['A']}
        missing = room.source.call('POST', '/lessons', script_id='missing', **parameters)
        self.assertEqual((missing.status, missing.data), (404, {'error': 'unknown_script'}))
        malformed = room.source.call('POST', '/lessons', script_id='bad', **parameters)
        self.assertEqual((malformed.status, malformed.data), (400, {'error': 'invalid_cue_sheet'}))
        self.assertEqual(room.mute('A', []).data, {'error': 'unknown_lesson'})
        self.assertEqual(room.open_lesson()['lesson_id'], 'class-1')
