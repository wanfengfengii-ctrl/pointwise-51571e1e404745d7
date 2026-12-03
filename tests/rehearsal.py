from dataclasses import dataclass
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode

from session.runtime import init_rehearsal, serve_monitor, serve_source


@dataclass(frozen=True)
class Response:
    status: int
    data: dict

    def ok(self) -> dict:
        if self.status != 200:
            raise AssertionError((self.status, self.data))
        return self.data


def request(port: int, method: str, path: str, parameters: dict) -> Response:
    connection = HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        if method == 'GET':
            connection.request(method, path + '?' + urlencode(parameters))
        else:
            body = json.dumps(parameters).encode('utf-8')
            connection.request(method, path, body, {'Content-Type': 'application/json'})
        reply = connection.getresponse()
        return Response(reply.status, json.loads(reply.read()))
    finally:
        connection.close()


class RunningService:
    def __init__(self, server):
        self.server = server
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        self.thread.start()

    def call(self, method: str, path: str, **parameters) -> Response:
        return request(self.server.server_port, method, path, parameters)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class Rehearsal:
    def __init__(self):
        self.temp = TemporaryDirectory(prefix='dubbing-rehearsal-')
        root = Path(self.temp.name)
        self.source_db = root / 'source.sqlite'
        self.monitor_db = root / 'monitor.sqlite'
        self.source = None
        self.monitor = None
        try:
            self.initialize()
            self.source = RunningService(serve_source(self.source_db, self.monitor_db))
            self.monitor = RunningService(serve_monitor(self.monitor_db))
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self.monitor is not None:
            self.monitor.close()
            self.monitor = None
        if self.source is not None:
            self.source.close()
            self.source = None
        self.temp.cleanup()

    def initialize(self) -> None:
        init_rehearsal(self.source_db, self.monitor_db)

    def disconnect_source(self) -> None:
        self.source.close()
        self.source = None
        self.source_db.unlink()

    def reopen_monitor(self) -> None:
        self.monitor.close()
        self.monitor = None
        self.monitor = RunningService(serve_monitor(self.monitor_db))

    def open_lesson(self, script_id='duet', lesson_id='class-1', seats=('A', 'B')) -> dict:
        return self.source.call('POST', '/lessons', lesson_id=lesson_id, script_id=script_id,
                                microphones=['mic-a', 'mic-b'], seats=list(seats)).ok()

    def capture(self, beat, source, sample, take=None, lesson_id='class-1') -> Response:
        return self.source.call('POST', '/samples', lesson_id=lesson_id, beat=beat, source=source,
                                take=take if take is not None else f'{source}-{beat}', sample=sample)

    def backing(self, lesson_id='class-1') -> list[dict]:
        return self.source.call('GET', '/backing', lesson_id=lesson_id).ok()['samples']

    def submit_backing(self, lesson_id='class-1') -> None:
        for sample in self.backing(lesson_id):
            self.source.call('POST', '/samples', **sample).ok()

    def frame(self, beat, lesson_id='class-1') -> dict:
        return self.source.call('GET', '/frames', lesson_id=lesson_id, beat=beat).ok()

    def receive(self, seat_id, frame, lesson_id='class-1') -> Response:
        return self.monitor.call('POST', '/monitor/inbox', lesson_id=lesson_id, seat_id=seat_id, frame=frame)

    def mute(self, seat_id, muted, lesson_id='class-1') -> Response:
        return self.monitor.call('POST', '/monitor/selection', lesson_id=lesson_id, seat_id=seat_id,
                                 muted=muted)

    def play(self, seat_id, beat, request_id=None, lesson_id='class-1') -> Response:
        return self.monitor.call('POST', '/monitor/play', lesson_id=lesson_id, seat_id=seat_id,
                                 beat=beat, request_id=request_id if request_id is not None else f'play-{beat}')

    def receipt(self, seat_id, request_id, lesson_id='class-1') -> Response:
        return self.monitor.call('GET', '/monitor/receipts', lesson_id=lesson_id, seat_id=seat_id,
                                 request_id=request_id)

    def review(self, review_id, lesson_id='class-1') -> Response:
        return self.monitor.call('POST', '/reviews', lesson_id=lesson_id, review_id=review_id)

    def read_review(self, review_id) -> Response:
        return self.monitor.call('GET', '/reviews', review_id=review_id)

    def stage_duet(self, *, second_mic_a=0) -> tuple[dict, dict]:
        self.open_lesson()
        self.submit_backing()
        self.capture(1, 'mic-a', 60).ok()
        self.capture(1, 'mic-b', 0).ok()
        self.capture(2, 'mic-a', second_mic_a).ok()
        self.capture(2, 'mic-b', 0).ok()
        return self.frame(1)['frame'], self.frame(2)['frame']


def main() -> None:
    expected = {'A': [100, 40], 'B': [90, 80]}
    downstream_expected = {
        'A': {'samples': [100, 40], 'sources': [['backing', 'mic-a', 'mic-b']] * 2, 'missing': []},
        'B': {'samples': [90, 80], 'sources': [['backing', 'mic-b']] * 2, 'missing': []},
    }
    with Rehearsal() as room:
        frames = room.stage_duet()
        for seat in ('A', 'B'):
            for frame in frames:
                if room.receive(seat, frame).ok()['frame'] != frame:
                    raise AssertionError('delivered frame differs from fixed program')
        room.disconnect_source()
        room.mute('B', ['mic-a']).ok()
        played = {seat: [room.play(seat, beat).ok()['receipt'] for beat in (1, 2)]
                  for seat in ('A', 'B')}
        actual = {seat: [receipt['sample'] for receipt in receipts] for seat, receipts in played.items()}
        sealed = room.review('class-close').ok()
        readback = room.read_review('class-close').ok()
        if actual != expected or readback != sealed:
            raise AssertionError({'played': actual, 'readback': readback})
        downstream_actual = {}
        for seat in readback['seats']:
            name = seat['seat_id']
            if seat['played'] != played[name]:
                raise AssertionError('review did not retain original receipts')
            downstream_actual[name] = {
                'samples': [row['sample'] for row in seat['played']],
                'sources': [row['selected_sources'] for row in seat['played']],
                'missing': seat['missing_beats'],
            }
        if downstream_actual != downstream_expected:
            raise AssertionError(downstream_actual)
        evidence = {
            'case_id': 'v4',
            'input': {
                'beats': [
                    {item['source']: item['sample'] for item in frame['sources']} for frame in frames
                ],
                'source_offline': not room.source_db.exists(),
                'muted': {'A': [], 'B': ['mic-a']},
            },
            'expected': expected,
            'actual': actual,
            'downstream_expected': downstream_expected,
            'downstream_actual': downstream_actual,
            'code_paths': ['program/assembly.py', 'program/delivery.py', 'monitor/inbox.py',
                           'monitor/playback.py', 'monitor/limiter.py', 'review/soundcheck.py',
                           'review/archive.py'],
            'oracle': 'A sums 90 + 60 and clips to 100, then halves 80. B omits 60, so 90 does not clip and 80 keeps unit gain.',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
