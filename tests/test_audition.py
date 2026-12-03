"""End-to-end coverage for the frozen two-version audition window."""
import copy
import json
import unittest

from program.assembly import FrameSource, ProgramFrame
from program.delivery import encode_frame
from tests.rehearsal import Rehearsal

LESSON = 'class-1'
SCRIPT = 'thresholds'
VERSIONS = {'whole': [], 'backing-only': ['mic-a', 'mic-b']}
WINDOW_1_3 = {'first_beat': 1, 'last_beat': 3, 'versions': VERSIONS}
WINDOW_1_4 = {'first_beat': 1, 'last_beat': 4, 'versions': VERSIONS}
WINDOW_2_3 = {'first_beat': 2, 'last_beat': 3, 'versions': VERSIONS}


def stage_thresholds(room: Rehearsal, audition: dict | None = WINDOW_1_3) -> None:
    room.source.call(
        'POST', '/lessons', lesson_id=LESSON, script_id=SCRIPT,
        microphones=['mic-a', 'mic-b'], seats=['A', 'B'], audition=audition,
    ).ok()
    room.submit_backing()
    for beat in range(1, 6):
        room.capture(beat, 'mic-a', 50 if beat == 1 else 0).ok()
        room.capture(beat, 'mic-b', 0).ok()


def ready_packet(room: Rehearsal, lesson_id: str = LESSON) -> dict:
    result = room.source.call('GET', '/auditions', lesson_id=lesson_id)
    assert result.status == 200, (result.status, result.data)
    return result.ok()['audition']


def audition_play(room: Rehearsal, seat: str, beat: int, version_id: str,
                  request_id: str | None = None, lesson_id: str = LESSON):
    return room.monitor.call(
        'POST', '/monitor/play', lesson_id=lesson_id, seat_id=seat, beat=beat,
        request_id=request_id if request_id is not None else f'play-{beat}',
        version_id=version_id,
    )


def receive_packet(room: Rehearsal, seat: str, packet: dict, lesson_id: str = LESSON):
    return room.monitor.call(
        'POST', '/monitor/auditions', lesson_id=lesson_id, seat_id=seat, audition=packet,
    )


def assert_packet_has_no_track_amplitudes(testcase: unittest.TestCase, packet: dict) -> None:
    # Source references carry identity/take only; every numeric packet field is
    # a finished post-limiter value with its continuation divisor.
    testcase.assertEqual(packet['lesson_id'], LESSON)
    testcase.assertIsInstance(packet['audition_id'], str)
    testcase.assertTrue(packet['audition_id'])
    for version in packet['versions'].values():
        for path in version['paths'].values():
            for entry in path:
                testcase.assertIn('sample', entry)
                testcase.assertIn('next_divisor', entry)
                for source in entry['sources']:
                    testcase.assertEqual(set(source), {'source', 'take'})
    json.dumps(packet, ensure_ascii=False)


class MainAuditionScenarioTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def test_first_scenario_from_auditions_md(self):
        room = self.room
        # Opening with the window is accepted and the convention is echoed.
        opened = room.source.call(
            'POST', '/lessons', lesson_id=LESSON, script_id=SCRIPT,
            microphones=['mic-a', 'mic-b'], seats=['A', 'B'], audition=WINDOW_1_3,
        ).ok()
        self.assertEqual(opened['audition']['audition_id'], f'{LESSON}:audition')
        self.assertEqual((opened['audition']['first_beat'], opened['audition']['last_beat']), (1, 3))

        # Missing any formal sample -> waiting.
        waiting = room.source.call('GET', '/auditions', lesson_id=LESSON)
        self.assertEqual((waiting.status, waiting.data['status']), (200, 'waiting'))

        room.submit_backing()
        for beat in range(1, 6):
            room.capture(beat, 'mic-a', 50 if beat == 1 else 0).ok()
            room.capture(beat, 'mic-b', 0).ok()

        ready = room.source.call('GET', '/auditions', lesson_id=LESSON).ok()
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(room.source.call('GET', '/auditions', lesson_id=LESSON).ok(), ready)
        packet = ready['audition']
        assert_packet_has_no_track_amplitudes(self, packet)

        # The frozen continuous trajectories from entry gain 1 are the oracle.
        self.assertEqual(
            [row['sample'] for row in packet['versions']['whole']['paths']['1']],
            [100, -50, 100],
        )
        self.assertEqual(
            [row['sample'] for row in packet['versions']['backing-only']['paths']['1']],
            [100, -100, 100],
        )

        # Controlled beats cannot be issued as ordinary frames.
        for beat in (1, 2, 3):
            blocked = room.source.call('GET', '/frames', lesson_id=LESSON, beat=beat)
            self.assertEqual((blocked.status, blocked.data['error']), (409, 'audition_frame_blocked'))

        # Seat A receives the fixed piece and can re-fetch the identical copy.
        received = receive_packet(room, 'A', packet).ok()
        self.assertEqual(received, {'status': 'received', 'audition': packet})
        self.assertEqual(receive_packet(room, 'A', packet).ok(), received)

        # Ordinary frames for out-of-window beats still flow.
        for beat in (4, 5):
            room.receive('A', room.frame(beat)['frame']).ok()
        room.disconnect_source()
        self.assertFalse(room.source_db.exists())

        first = audition_play(room, 'A', 1, 'whole').ok()['receipt']
        self.assertEqual(first['sample'], 100)
        self.assertEqual(first['version_id'], 'whole')
        self.assertEqual(first['audition_id'], packet['audition_id'])
        self.assertEqual(first['frame_id'], f'{LESSON}:1')
        self.assertEqual(first['play_order'], 1)
        self.assertEqual(first['selected_sources'], ['backing', 'mic-a', 'mic-b'])
        self.assertEqual(first['provenance'], [
            {'source': 'backing', 'take': 'thresholds-backing-1'},
            {'source': 'mic-a', 'take': 'mic-a-1'},
            {'source': 'mic-b', 'take': 'mic-b-1'},
        ])

        one_beat = room.review('one-beat').ok()
        self.assertEqual(one_beat['seats'][0]['received_unplayed_beats'], [2, 3, 4, 5])
        self.assertEqual(one_beat['seats'][0]['missing_beats'], [2, 3, 4, 5, 6, 7, 8])

        # Reopen the seat service: history and the received piece survive.
        room.reopen_monitor()
        self.assertEqual(receive_packet(room, 'A', packet).ok(), received)

        second = audition_play(room, 'A', 2, 'backing-only').ok()['receipt']
        self.assertEqual(second['sample'], -100)
        self.assertEqual(second['version_id'], 'backing-only')
        self.assertEqual(second['provenance'], [
            {'source': 'backing', 'take': 'thresholds-backing-2'},
        ])

        # Switching back to whole at beat 3 fails the prefix match (beat 2 was -100).
        rejected = audition_play(room, 'A', 3, 'whole')
        self.assertEqual(rejected.status, 409)
        self.assertEqual(room.receipt('A', 'play-3').status, 404)

        third = audition_play(room, 'A', 3, 'backing-only').ok()['receipt']
        self.assertEqual(third['sample'], 100)
        self.assertEqual(third['version_id'], 'backing-only')

        fourth = room.play('A', 4).ok()['receipt']
        fifth = room.play('A', 5).ok()['receipt']
        self.assertEqual((fourth['sample'], fifth['sample']), (100, 80))
        self.assertNotIn('version_id', fourth)
        self.assertNotIn('audition_id', fourth)

        receipts = [first, second, third, fourth, fifth]
        self.assertEqual([row['sample'] for row in receipts], [100, -100, 100, 100, 80])
        self.assertEqual(
            [row['version_id'] for row in receipts[:3]],
            ['whole', 'backing-only', 'backing-only'],
        )
        self.assertTrue(all(row['audition_id'] == packet['audition_id'] for row in receipts[:3]))

        # Successful number replay with same lesson/seat/beat/version returns the first act.
        self.assertEqual(audition_play(room, 'A', 1, 'whole').ok()['receipt'], first)
        changed_version = audition_play(room, 'A', 1, 'backing-only')
        self.assertEqual(changed_version.status, 409)
        self.assertEqual(room.receipt('A', 'play-1').ok()['receipt'], first)
        changed_beat = room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='A', beat=2,
            request_id='play-1', version_id='whole',
        )
        self.assertEqual(changed_beat.status, 409)

        # Sealed review stays frozen; a new review reflects the later plays.
        self.assertEqual(room.read_review('one-beat').ok(), one_beat)
        final_review = room.review('after-window').ok()
        self.assertEqual(final_review['seats'][0]['played'], receipts)
        self.assertEqual(final_review['seats'][0]['missing_beats'], [6, 7, 8])
        self.assertEqual(final_review['seats'][0]['received_unplayed_beats'], [])

        # Seat B can independently receive the same fixed piece without playing.
        self.assertEqual(receive_packet(room, 'B', packet).ok()['audition'], packet)
        b_review = room.review('b-only-received').ok()
        self.assertEqual(b_review['seats'][1]['received_unplayed_beats'], [1, 2, 3])


class ControlWindowTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def test_window_1_to_4_blocks_whole_at_four_despite_equal_beat_three(self):
        room = self.room
        stage_thresholds(room, WINDOW_1_4)
        packet = ready_packet(room)
        receive_packet(room, 'A', packet).ok()
        # Beat 5 is outside the 1-4 window and uses an ordinary delivered frame.
        room.receive('A', room.frame(5)['frame']).ok()
        room.disconnect_source()

        self.assertEqual(audition_play(room, 'A', 1, 'whole').ok()['receipt']['sample'], 100)
        self.assertEqual(
            audition_play(room, 'A', 2, 'backing-only').ok()['receipt']['sample'], -100,
        )
        self.assertEqual(
            audition_play(room, 'A', 3, 'backing-only').ok()['receipt']['sample'], 100,
        )
        # Both continuous versions happen to give 100 at beat 3, but the whole
        # trajectory's beat 2 would be -50, conflicting with the heard -100.
        blocked = audition_play(room, 'A', 4, 'whole')
        self.assertEqual(blocked.status, 409)
        self.assertEqual(room.receipt('A', 'play-4').status, 404)
        fourth = audition_play(room, 'A', 4, 'backing-only').ok()['receipt']
        self.assertEqual(fourth['sample'], 100)
        # Leaving the window carries the backing-only post-state (half gain at 4).
        fifth = room.play('A', 5).ok()['receipt']
        self.assertEqual(fifth['sample'], 80)

    def test_window_2_to_3_two_seats_entry_gain(self):
        room = self.room
        stage_thresholds(room, WINDOW_2_3)
        packet = ready_packet(room)
        self.assertEqual(
            [row['sample'] for row in packet['versions']['backing-only']['paths']['1']],
            [-100, 100],
        )
        self.assertEqual(
            [row['sample'] for row in packet['versions']['backing-only']['paths']['2']],
            [-50, 100],
        )
        for seat in ('A', 'B'):
            receive_packet(room, seat, packet).ok()
            room.receive(seat, room.frame(1)['frame']).ok()
        room.disconnect_source()

        # A hears beat 1 with all microphones: 150 clips to 100 and enters the
        # window with half gain (divisor 2).
        a_first = room.play('A', 1).ok()['receipt']
        self.assertEqual(a_first['sample'], 100)
        # B mutes both microphones for ordinary beat 1: backing 100, unit gain.
        room.mute('B', ['mic-a', 'mic-b']).ok()
        b_first = room.play('B', 1).ok()['receipt']
        self.assertEqual(b_first['sample'], 100)

        a_two = audition_play(room, 'A', 2, 'backing-only', request_id='a-2').ok()['receipt']
        b_two = audition_play(room, 'B', 2, 'backing-only', request_id='b-2').ok()['receipt']
        self.assertEqual((a_two['sample'], b_two['sample']), (-50, -100))
        self.assertEqual(a_two['audition_id'], packet['audition_id'])
        self.assertEqual(b_two['audition_id'], packet['audition_id'])

        a_three = audition_play(room, 'A', 3, 'backing-only', request_id='a-3').ok()['receipt']
        b_three = audition_play(room, 'B', 3, 'backing-only', request_id='b-3').ok()['receipt']
        self.assertEqual((a_three['sample'], b_three['sample']), (100, 100))

        # Reopen the seat service: entry-gain basis and first acts persist.
        room.reopen_monitor()
        self.assertEqual(
            audition_play(room, 'A', 2, 'backing-only', request_id='a-2').ok()['receipt'],
            a_two,
        )
        self.assertEqual(
            audition_play(room, 'B', 2, 'backing-only', request_id='b-2').ok()['receipt'],
            b_two,
        )


class AuditionContractTest(unittest.TestCase):
    def setUp(self):
        self.room = Rehearsal()
        self.addCleanup(self.room.close)

    def open_audition(self, audition=WINDOW_1_3, lesson_id=LESSON, **extra):
        params = dict(
            lesson_id=lesson_id, script_id=SCRIPT,
            microphones=['mic-a', 'mic-b'], seats=['A', 'B'],
        )
        if audition is not None:
            params['audition'] = audition
        params.update(extra)
        return self.room.source.call('POST', '/lessons', **params)

    def test_opening_validation_and_fixed_reopen(self):
        bad_cases = [
            ('audition is a list', {'first_beat': 1, 'last_beat': 3, 'versions': []}),
            ('missing last_beat', {'first_beat': 1, 'versions': VERSIONS}),
            ('extra field', {**WINDOW_1_3, 'bogus': 1}),
            ('window shorter than two beats', {'first_beat': 1, 'last_beat': 1, 'versions': VERSIONS}),
            ('window before cue', {'first_beat': 0, 'last_beat': 2, 'versions': VERSIONS}),
            ('window after cue', {'first_beat': 7, 'last_beat': 9, 'versions': VERSIONS}),
            ('one version', {'first_beat': 1, 'last_beat': 3, 'versions': {'whole': []}}),
            ('three versions', {'first_beat': 1, 'last_beat': 3,
                                'versions': {'whole': [], 'bo': ['mic-a'], 'x': ['mic-b']}}),
            ('empty version name', {'first_beat': 1, 'last_beat': 3,
                                    'versions': {'': [], 'backing-only': ['mic-a', 'mic-b']}}),
            ('unknown microphone', {'first_beat': 1, 'last_beat': 3,
                                     'versions': {'whole': [], 'bo': ['mic-c']}}),
            ('backing cannot be muted', {'first_beat': 1, 'last_beat': 3,
                                        'versions': {'whole': [], 'bo': ['backing']}}),
            ('duplicate muted mic', {'first_beat': 1, 'last_beat': 3,
                                     'versions': {'whole': ['mic-a', 'mic-a'],
                                                   'bo': ['mic-a', 'mic-b']}}),
            ('identical mute sets', {'first_beat': 1, 'last_beat': 3,
                                     'versions': {'whole': [], 'other': []}}),
            ('non-integer beat', {'first_beat': '1', 'last_beat': 3, 'versions': VERSIONS}),
        ]
        for label, spec in bad_cases:
            with self.subTest(label=label):
                response = self.open_audition(audition=spec, lesson_id=f'bad-{label[:4]}')
                self.assertEqual(response.status, 400, (label, response.status, response.data))

        # Unknown top-level field on the ordinary opening request is 400 too.
        extra_field = self.open_audition(audition=None, bogus=1)
        self.assertEqual(extra_field.status, 400)

        self.assertEqual(self.open_audition().status, 200)
        # Same convention, even with flipped version-key order, reopens the original.
        flipped = {
            'first_beat': 1, 'last_beat': 3,
            'versions': {'backing-only': ['mic-b', 'mic-a'], 'whole': []},
        }
        reopened = self.open_audition(audition=flipped)
        self.assertEqual(reopened.status, 200, reopened.data)
        self.assertEqual(reopened.data['audition']['versions']['backing-only'], ['mic-a', 'mic-b'])

        changed_window = copy.deepcopy(WINDOW_1_3)
        changed_window['last_beat'] = 4
        self.assertEqual(self.open_audition(audition=changed_window).status, 409)
        self.assertEqual(self.open_audition(audition=None).status, 409)
        changed_versions = copy.deepcopy(WINDOW_1_3)
        changed_versions['versions'] = {'whole': ['mic-a'], 'backing-only': ['mic-a', 'mic-b']}
        self.assertEqual(self.open_audition(audition=changed_versions).status, 409)

    def test_unknown_lesson_and_seat(self):
        missing_lesson = self.room.source.call('GET', '/auditions', lesson_id='ghost')
        self.assertEqual((missing_lesson.status, missing_lesson.data),
                         (404, {'error': 'unknown_lesson'}))
        packet_like = {'audition_id': 'x', 'lesson_id': 'ghost'}
        receive_ghost = self.room.monitor.call(
            'POST', '/monitor/auditions', lesson_id='ghost', seat_id='A', audition=packet_like,
        )
        self.assertEqual(receive_ghost.status, 404)

        stage_thresholds(self.room)
        packet = ready_packet(self.room)
        unknown_seat = receive_packet(self.room, 'ghost-seat', packet)
        self.assertEqual((unknown_seat.status, unknown_seat.data['error']),
                         (404, 'unknown_seat'))

        unknown_play = self.room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='ghost-seat',
            beat=1, request_id='r', version_id='whole',
        )
        self.assertEqual(unknown_play.status, 404)

    def test_monitor_packet_conflicts_and_plain_lesson(self):
        # A plain lesson never enabled audition cannot receive a piece.
        self.room.open_lesson('thresholds')
        plain = self.room.monitor.call(
            'POST', '/monitor/auditions', lesson_id=LESSON, seat_id='A',
            audition={'audition_id': 'made-up', 'lesson_id': LESSON},
        )
        self.assertEqual((plain.status, plain.data['error']),
                         (409, 'audition_not_enabled'))

        room = Rehearsal()
        self.addCleanup(room.close)
        stage_thresholds(room)
        packet = ready_packet(room)
        self.assertEqual(receive_packet(room, 'A', packet).status, 200)

        different = copy.deepcopy(packet)
        different['last_beat'] = 2
        conflict = receive_packet(room, 'A', different)
        self.assertEqual((conflict.status, conflict.data['error']),
                         (409, 'audition_conflict'))

        cross_lesson = copy.deepcopy(packet)
        cross_lesson['lesson_id'] = 'other-class'
        cross = room.monitor.call(
            'POST', '/monitor/auditions', lesson_id=LESSON, seat_id='A',
            audition=cross_lesson,
        )
        self.assertEqual((cross.status, cross.data['error']),
                         (409, 'audition_scope_mismatch'))

    def test_play_parameter_validation(self):
        stage_thresholds(self.room)
        packet = ready_packet(self.room)
        receive_packet(self.room, 'A', packet).ok()

        missing_version = self.room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='A', beat=1, request_id='no-ver',
        )
        self.assertEqual((missing_version.status, missing_version.data['error']),
                         (400, 'invalid_version'))

        unknown_version = audition_play(self.room, 'A', 1, 'ghost', request_id='bad-ver')
        self.assertEqual((unknown_version.status, unknown_version.data['error']),
                         (400, 'unknown_version'))

        numeric_version = self.room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='A', beat=1,
            request_id='num-ver', version_id=7,
        )
        self.assertEqual(numeric_version.status, 400)

        outside_window = self.room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='A', beat=4,
            request_id='outside', version_id='whole',
        )
        self.assertEqual((outside_window.status, outside_window.data['error']),
                         (400, 'invalid_parameters'))

        extra_field = self.room.monitor.call(
            'POST', '/monitor/play', lesson_id=LESSON, seat_id='A', beat=1,
            request_id='extra', version_id='whole', unexpected=1,
        )
        self.assertEqual(extra_field.status, 400)
        # No first act was created by the rejected calls.
        self.assertEqual(self.room.receipt('A', 'no-ver').status, 404)
        self.assertEqual(self.room.receipt('A', 'bad-ver').status, 404)

    def test_missing_packet_and_out_of_order_follow_waiting(self):
        stage_thresholds(self.room)
        missing_piece = audition_play(self.room, 'A', 1, 'whole', request_id='waiting-piece')
        self.assertEqual(missing_piece.status, 200)
        self.assertEqual(missing_piece.data, {
            'status': 'waiting', 'reason': 'missing_audition', 'next_beat': 1,
        })

        packet = ready_packet(self.room)
        receive_packet(self.room, 'A', packet).ok()
        out_of_order = audition_play(self.room, 'A', 2, 'backing-only', request_id='skip-one')
        self.assertEqual(out_of_order.status, 200)
        self.assertEqual(out_of_order.data['status'], 'waiting')
        self.assertEqual(out_of_order.data['reason'], 'out_of_order')
        self.assertEqual(out_of_order.data['next_beat'], 1)
        self.assertEqual(self.room.receipt('A', 'skip-one').status, 404)

        first = audition_play(self.room, 'A', 1, 'whole', request_id='waiting-piece').ok()
        self.assertEqual(first['receipt']['sample'], 100)

    def test_inbox_of_controlled_beat_is_rejected(self):
        stage_thresholds(self.room)
        packet = ready_packet(self.room)
        receive_packet(self.room, 'A', packet).ok()
        frame = ProgramFrame(
            f'{LESSON}:1', LESSON, 1, 99,
            (
                FrameSource('backing', 'thresholds-backing-1', 100),
                FrameSource('mic-a', 'mic-a-1', 50),
                FrameSource('mic-b', 'mic-b-1', 0),
            ),
        )
        rejected = self.room.receive('A', encode_frame(frame))
        self.assertEqual((rejected.status, rejected.data['error']),
                         (409, 'audition_inbox_blocked'))

    def test_pickup_window_on_nonzero_beat_span(self):
        room = self.room
        window = {'first_beat': 7, 'last_beat': 8,
                  'versions': {'whole': [], 'backing-only': ['mic-a', 'mic-b']}}
        room.source.call(
            'POST', '/lessons', lesson_id=LESSON, script_id='pickup',
            microphones=['mic-a', 'mic-b'], seats=['A'], audition=window,
        ).ok()
        room.submit_backing()
        for beat in (7, 8):
            room.capture(beat, 'mic-a', 0).ok()
            room.capture(beat, 'mic-b', 0).ok()
        packet = ready_packet(room)
        self.assertEqual([entry['beat'] for entry in packet['versions']['whole']['paths']['1']], [7, 8])
        receive_packet(room, 'A', packet).ok()
        room.disconnect_source()
        first = audition_play(room, 'A', 7, 'whole').ok()['receipt']
        second = audition_play(room, 'A', 8, 'backing-only').ok()['receipt']
        # pickup backing samples are 20 and 18 with zero mics: no clipping.
        self.assertEqual((first['sample'], second['sample']), (20, 18))
        self.assertEqual((first['play_order'], second['play_order']), (1, 2))
        self.assertEqual(first['frame_id'], f'{LESSON}:7')
        review = room.review('pickup-review').ok()
        seat = review['seats'][0]
        self.assertEqual(seat['missing_beats'], [])
        self.assertEqual(seat['received_unplayed_beats'], [])

    def test_ordinary_lesson_and_out_of_window_play_unchanged(self):
        room = self.room
        frames = room.stage_duet()
        for seat in ('A', 'B'):
            for frame in frames:
                room.receive(seat, frame).ok()
        room.disconnect_source()
        room.mute('B', ['mic-a']).ok()
        a = [room.play('A', beat).ok()['receipt'] for beat in (1, 2)]
        b = [room.play('B', beat).ok()['receipt'] for beat in (1, 2)]
        self.assertEqual([row['sample'] for row in a], [100, 40])
        self.assertEqual([row['sample'] for row in b], [90, 80])
        self.assertNotIn('audition_id', a[0])
        review = room.review('ordinary-close').ok()
        self.assertEqual(room.read_review('ordinary-close').ok(), review)


if __name__ == '__main__':
    unittest.main()
