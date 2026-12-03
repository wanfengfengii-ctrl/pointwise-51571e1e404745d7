from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import unittest

from tests.rehearsal import Rehearsal


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def test_late_selection_after_source_disconnect(self):
        room = self.room
        frames = room.stage_duet()
        for seat in ('A', 'B'):
            for frame in frames:
                self.assertEqual(room.receive(seat, frame).ok(), {'status': 'received', 'frame': frame})
        room.disconnect_source()
        self.assertFalse(room.source_db.exists())
        self.assertEqual(room.mute('B', ['mic-a']).ok()['muted'], ['mic-a'])
        a = [room.play('A', beat).ok()['receipt'] for beat in (1, 2)]
        b = [room.play('B', beat).ok()['receipt'] for beat in (1, 2)]
        self.assertEqual([row['sample'] for row in a], [100, 40])
        self.assertEqual([row['sample'] for row in b], [90, 80])
        self.assertEqual(a[0]['selected_sources'], ['backing', 'mic-a', 'mic-b'])
        self.assertEqual(b[0]['selected_sources'], ['backing', 'mic-b'])
        self.assertEqual(b[0]['provenance'], [
            {'source': 'backing', 'take': 'duet-backing-1'}, {'source': 'mic-b', 'take': 'mic-b-1'},
        ])
        sealed = room.review('late-selection').ok()
        self.assertEqual(room.read_review('late-selection').ok(), sealed)
        self.assertEqual([item['played'] for item in sealed['seats']], [a, b])

    def test_colliding_mix_distinct_backing_and_both_muted(self):
        outcomes = []
        for backing, voice in ((90, 60), (60, 90)):
            with self.subTest(backing=backing), Rehearsal() as room:
                room.open_lesson()
                room.capture(1, 'backing', backing).ok()
                room.capture(1, 'mic-a', voice).ok()
                room.capture(1, 'mic-b', 0).ok()
                frame = room.frame(1)['frame']
                for seat in ('A', 'B'):
                    room.receive(seat, frame).ok()
                room.disconnect_source()
                self.assertEqual(room.mute('B', ['mic-b', 'mic-a']).ok()['muted'], ['mic-a', 'mic-b'])
                a = room.play('A', 1).ok()['receipt']
                b = room.play('B', 1).ok()['receipt']
                self.assertEqual(a['sample'], 100)
                self.assertEqual(b['selected_sources'], ['backing'])
                self.assertEqual(b['provenance'], [{'source': 'backing', 'take': 'backing-1'}])
                outcomes.append(b['sample'])
        self.assertEqual(outcomes, [90, 60])

    def test_no_skip_over_missing_frame(self):
        room = self.room
        first, second = room.stage_duet()
        self.assertEqual(room.receive('A', second).ok()['frame'], second)
        self.assertEqual(room.receive('A', second).ok()['frame'], second)
        conflict = deepcopy(second)
        conflict['sources'][0]['sample'] = 81
        rejected = room.receive('A', conflict)
        self.assertEqual((rejected.status, rejected.data), (409, {'error': 'inbox_conflict'}))
        mismatch = deepcopy(first)
        mismatch['sources'][1]['source'] = 'other'
        self.assertEqual(room.receive('A', mismatch).data, {'error': 'frame_sources_mismatch'})
        room.disconnect_source()
        self.assertEqual(room.play('A', 2, 'second').ok(),
                         {'status': 'waiting', 'reason': 'out_of_order', 'next_beat': 1})
        self.assertEqual(room.play('A', 1, 'first').ok(),
                         {'status': 'waiting', 'reason': 'missing_frame', 'next_beat': 1})
        self.assertEqual(room.receipt('A', 'second').status, 404)
        self.assertEqual(room.receipt('A', 'first').status, 404)
        before = room.review('waiting').ok()['seats'][0]
        self.assertEqual((before['played'], before['missing_beats'], before['received_unplayed_beats']),
                         ([], [1, 2], [2]))
        room.receive('A', first).ok()
        receipts = [room.play('A', beat, number).ok()['receipt']
                    for beat, number in ((1, 'first'), (2, 'second'))]
        self.assertEqual([(row['beat'], row['play_order'], row['sample']) for row in receipts],
                         [(1, 1, 100), (2, 2, 40)])
        self.assertEqual(room.play('A', 2, 'new-number').ok(),
                         {'status': 'waiting', 'reason': 'out_of_order', 'next_beat': None})

    def _listen_to_backing(self, script_id, length):
        room = self.room
        room.open_lesson(script_id, seats=('A',))
        room.submit_backing()
        for beat in range(1, length + 1):
            room.capture(beat, 'mic-a', 0).ok()
            room.capture(beat, 'mic-b', 0).ok()
            room.receive('A', room.frame(beat)['frame']).ok()
        room.disconnect_source()
        return [room.play('A', beat).ok()['receipt']['sample'] for beat in range(1, length + 1)]

    def test_signed_peak_and_decay(self):
        self.assertEqual(self._listen_to_backing('falling', 3), [-100, -41, -80])
        self.assertEqual(self.room.receipt('A', 'play-2').ok()['receipt']['sample'], -41)

    def test_threshold_before_and_after_half_gain(self):
        self.assertEqual(self._listen_to_backing('thresholds', 8), [100, -100, 100, 100, 80, 100, 100, 40])

    def test_reopen_replay_preserves_first_play(self):
        room = self.room
        frames = room.stage_duet(second_mic_a=60)
        for seat in ('A', 'B'):
            for frame in frames:
                room.receive(seat, frame).ok()
        room.mute('A', ['mic-b']).ok()
        room.mute('B', ['mic-a']).ok()
        first = room.play('A', 1, 'first').ok()
        self.assertEqual(first['receipt']['sample'], 100)
        self.assertEqual(first['receipt']['selected_sources'], ['backing', 'mic-a'])
        room.initialize()
        room.disconnect_source()
        room.reopen_monitor()
        self.assertEqual(room.play('B', 1).ok()['receipt']['sample'], 90)
        self.assertEqual(room.mute('A', ['mic-a']).ok()['muted'], ['mic-a'])
        rejected = room.mute('A', ['backing'])
        self.assertEqual((rejected.status, rejected.data), (400, {'error': 'unknown_microphone'}))
        self.assertEqual(room.mute('unknown-seat', []).status, 404)
        self.assertEqual(room.receipt('A', 'first').ok(), first)
        self.assertEqual(room.play('A', 1, 'first').ok(), first)
        conflict = room.play('A', 2, 'first')
        self.assertEqual((conflict.status, conflict.data), (409, {'error': 'request_conflict'}))
        second = room.play('A', 2, 'second').ok()['receipt']
        self.assertEqual((second['sample'], second['selected_sources']), (40, ['backing', 'mic-b']))
        self.assertEqual(room.play('A', 1, 'first').ok(), first)

    def test_concurrent_first_play_commits_one_receipt(self):
        room = self.room
        first, second = room.stage_duet()
        room.receive('A', first).ok()
        room.receive('A', second).ok()
        with ThreadPoolExecutor(max_workers=2) as callers:
            results = list(callers.map(lambda number: room.play('A', 1, number).ok(), ('r1', 'r2')))
        self.assertCountEqual([item['status'] for item in results], ['played', 'waiting'])
        receipt = next(item['receipt'] for item in results if item['status'] == 'played')
        self.assertEqual(receipt['sample'], 100)
        self.assertEqual(room.play('A', 1, receipt['request_id']).ok()['receipt'], receipt)
        self.assertEqual(room.play('A', 2).ok()['receipt']['sample'], 40)
        played = room.review('concurrent').ok()['seats'][0]['played']
        self.assertEqual([item['beat'] for item in played], [1, 2])
