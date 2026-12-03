"""The same five-beat rehearsal with ordinary and audition calls."""
import argparse
import json

from tests.rehearsal import Rehearsal


LESSON = 'class-1'
AUDITION = {
    'first_beat': 1,
    'last_beat': 3,
    'versions': {'whole': [], 'backing-only': ['mic-a', 'mic-b']},
}


def prepare(room, audition=False):
    if audition:
        room.source.call(
            'POST', '/lessons', lesson_id=LESSON, script_id='thresholds',
            microphones=['mic-a', 'mic-b'], seats=['A', 'B'], audition=AUDITION,
        ).ok()
        waiting = room.source.call('GET', '/auditions', lesson_id=LESSON).ok()
        assert waiting['status'] == 'waiting', waiting
    else:
        room.open_lesson('thresholds')
    room.submit_backing()
    for beat in range(1, 6):
        room.capture(beat, 'mic-a', 50 if beat == 1 else 0).ok()
        room.capture(beat, 'mic-b', 0).ok()


def legacy_demo():
    with Rehearsal() as room:
        prepare(room)
        for beat in range(1, 6):
            room.receive('A', room.frame(beat)['frame']).ok()
        room.disconnect_source()
        first = room.play('A', 1).ok()['receipt']
        original_review = room.review('before-change').ok()
        room.reopen_monitor()
        room.mute('A', ['mic-a', 'mic-b']).ok()
        second = room.play('A', 2).ok()['receipt']
        room.mute('A', []).ok()
        receipts = [first, second]
        receipts.extend(room.play('A', beat).ok()['receipt'] for beat in (3, 4, 5))
        observed = [receipt['sample'] for receipt in receipts]
        assert observed == [100, -50, 100, 100, 80], observed
        assert room.read_review('before-change').ok() == original_review
        assert room.review('after-change').ok()['seats'][0]['played'] == receipts
        print(json.dumps({'ordinary_samples': observed, 'old_review': original_review}, ensure_ascii=False))


def audition_demo():
    with Rehearsal() as room:
        prepare(room, audition=True)
        ready = room.source.call('GET', '/auditions', lesson_id=LESSON).ok()
        assert ready['status'] == 'ready', ready
        assert room.source.call('GET', '/auditions', lesson_id=LESSON).ok() == ready
        packet = ready['audition']
        assert room.source.call('GET', '/frames', lesson_id=LESSON, beat=1).status == 409
        received = room.monitor.call(
            'POST', '/monitor/auditions', lesson_id=LESSON, seat_id='A', audition=packet,
        ).ok()
        assert received['status'] == 'received' and received['audition'] == packet
        assert room.monitor.call(
            'POST', '/monitor/auditions', lesson_id=LESSON, seat_id='A', audition=packet,
        ).ok() == received
        for beat in (4, 5):
            room.receive('A', room.frame(beat)['frame']).ok()
        room.disconnect_source()

        def play(beat, version):
            return room.monitor.call(
                'POST', '/monitor/play', lesson_id=LESSON, seat_id='A',
                beat=beat, request_id=f'play-{beat}', version_id=version,
            )

        first = play(1, 'whole').ok()['receipt']
        old = room.review('one-beat').ok()
        assert old['seats'][0]['received_unplayed_beats'] == [2, 3, 4, 5]
        room.reopen_monitor()
        second = play(2, 'backing-only').ok()['receipt']
        assert play(3, 'whole').status == 409
        assert room.receipt('A', 'play-3').status == 404
        third = play(3, 'backing-only').ok()['receipt']
        receipts = [first, second, third]
        receipts.extend(room.play('A', beat).ok()['receipt'] for beat in (4, 5))
        samples = [row['sample'] for row in receipts]
        assert samples == [100, -100, 100, 100, 80], samples
        assert [row['version_id'] for row in receipts[:3]] == ['whole', 'backing-only', 'backing-only']
        assert all(row['audition_id'] == packet['audition_id'] for row in receipts[:3])
        assert first['provenance'] == [
            {'source': 'backing', 'take': 'thresholds-backing-1'},
            {'source': 'mic-a', 'take': 'mic-a-1'},
            {'source': 'mic-b', 'take': 'mic-b-1'},
        ]
        assert second['provenance'] == [{'source': 'backing', 'take': 'thresholds-backing-2'}]
        assert play(1, 'whole').ok()['receipt'] == first
        assert play(1, 'backing-only').status == 409
        assert room.receipt('A', 'play-1').ok()['receipt'] == first
        assert room.read_review('one-beat').ok() == old
        final_review = room.review('after-window').ok()
        assert final_review['seats'][0]['played'] == receipts
        print(json.dumps({
            'samples': samples, 'audition': packet,
            'old_review': old, 'final_review': final_review,
        }, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--audition', action='store_true')
    args = parser.parse_args()
    if args.audition:
        audition_demo()
    else:
        legacy_demo()


if __name__ == '__main__':
    main()
