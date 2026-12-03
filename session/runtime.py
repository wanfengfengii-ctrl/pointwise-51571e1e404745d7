import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, urlsplit

from intake.backing import prepare_backing_submissions
from intake.capture import capture_sample
from intake.source_ledger import init_samples
from monitor.audition import accept_audition_packet, init_audition_delivery
from monitor.inbox import accept_frame, init_inbox
from monitor.playback import play
from monitor.receipts import init_receipts, lookup_receipt
from monitor.seat_state import init_seat_state
from monitor.selection import init_selections, set_selection
from program.assembly import ProgramFrame
from program.delivery import decode_frame, encode_frame
from program.frame_store import init_frames
from program.issue import issue_frame
from review.archive import init_review_archive, read_review
from review.seal import create_review
from session.audition import (
    init_audition_conventions, read_audition_convention, read_audition_delivery,
)
from session.catalog import RehearsalError, init_lessons, require_id, require_lesson, require_seat
from session.opening import open_lesson
from session.script import seed_scripts


def _distinct_paths(source_db: str | Path, monitor_db: str | Path) -> tuple[Path, Path]:
    source, monitor = Path(source_db).resolve(), Path(monitor_db).resolve()
    if source == monitor or (source.exists() and monitor.exists() and source.samefile(monitor)):
        raise ValueError('source and monitor databases must be different files')
    return source, monitor


def init_rehearsal(source_db: str | Path, monitor_db: str | Path) -> None:
    source, monitor = _distinct_paths(source_db, monitor_db)
    for path in (source, monitor):
        path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        seed_scripts(db)
        init_lessons(db)
        init_samples(db)
        init_frames(db)
        init_audition_conventions(db)
    with closing(sqlite3.connect(monitor, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        init_lessons(db)
        init_inbox(db)
        init_selections(db)
        init_seat_state(db)
        init_receipts(db)
        init_review_archive(db)
        init_audition_conventions(db)
        init_audition_delivery(db)


def _required(args: dict, *fields: str) -> tuple:
    if args.keys() != set(fields):
        raise RehearsalError('invalid_parameters')
    return tuple(args[field] for field in fields)


def _query_object(query: str) -> dict:
    try:
        args = parse_qs(query, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise RehearsalError('invalid_query') from exc
    if any(len(values) != 1 for values in args.values()):
        raise RehearsalError('invalid_query')
    return {name: values[0] for name, values in args.items()}


def _lesson_arguments(args: dict) -> tuple[str, str, list, list, object]:
    required = {'lesson_id', 'script_id', 'microphones', 'seats'}
    keys = set(args)
    if not keys <= required | {'audition'} or not required <= keys:
        raise RehearsalError('invalid_parameters')
    return (
        args['lesson_id'], args['script_id'], args['microphones'], args['seats'],
        args.get('audition'),
    )


def _source_request(db: sqlite3.Connection, desk: Path, method: str, path: str, args: dict) -> dict:
    match method, path:
        case 'POST', '/lessons':
            lesson_id, script_id, microphones, seats, audition_spec = _lesson_arguments(args)
            db.execute('ATTACH DATABASE ? AS desk', (desk.as_uri() + '?mode=rw',))
            lesson = open_lesson(
                db, lesson_id, script_id, microphones, seats,
                audition_spec=audition_spec, publish_to_desk=True,
            )
            result = lesson.to_dict()
            convention = read_audition_convention(db, lesson.lesson_id)
            if convention is not None:
                result['audition'] = convention.opening_view()
            return result
        case 'GET', '/auditions':
            lesson_id, = _required(args, 'lesson_id')
            return read_audition_delivery(db, lesson_id)
        case 'GET', '/backing':
            lesson_id, = _required(args, 'lesson_id')
            return {'samples': [row.to_dict() for row in prepare_backing_submissions(db, lesson_id)]}
        case 'POST', '/samples':
            parameters = _required(args, 'lesson_id', 'beat', 'source', 'take', 'sample')
            return capture_sample(db, *parameters).to_dict()
        case 'GET', '/frames':
            lesson_id, beat_text = _required(args, 'lesson_id', 'beat')
            try:
                beat = int(beat_text)
            except ValueError as exc:
                raise RehearsalError('invalid_beat') from exc
            result = issue_frame(db, lesson_id, beat)
            if isinstance(result, ProgramFrame):
                return {'status': 'ready', 'frame': encode_frame(result)}
            return {'status': 'waiting', 'missing_sources': list(result)}
        case _:
            raise RehearsalError('unknown_route', 404)


def _play_arguments(args: dict) -> tuple[str, str, int, str, str | None]:
    required = {'lesson_id', 'seat_id', 'beat', 'request_id'}
    keys = set(args)
    if not keys <= required | {'version_id'} or not required <= keys:
        raise RehearsalError('invalid_parameters')
    return (
        args['lesson_id'], args['seat_id'], args['beat'], args['request_id'],
        args.get('version_id'),
    )


def _monitor_request(db: sqlite3.Connection, method: str, path: str, args: dict) -> dict:
    match method, path:
        case 'POST', '/monitor/auditions':
            lesson_id, seat_id, packet = _required(args, 'lesson_id', 'seat_id', 'audition')
            stored = accept_audition_packet(db, lesson_id, seat_id, packet)
            return {'status': 'received', 'audition': stored}
        case 'POST', '/monitor/inbox':
            lesson_id, seat_id, payload = _required(args, 'lesson_id', 'seat_id', 'frame')
            stored = accept_frame(db, lesson_id, seat_id, decode_frame(payload))
            return {'status': 'received', 'frame': encode_frame(stored)}
        case 'POST', '/monitor/selection':
            lesson_id, seat_id, muted = _required(args, 'lesson_id', 'seat_id', 'muted')
            ordered = set_selection(db, lesson_id, seat_id, muted)
            return {'lesson_id': lesson_id, 'seat_id': seat_id, 'muted': list(ordered)}
        case 'POST', '/monitor/play':
            lesson_id, seat_id, beat, request_id, version_id = _play_arguments(args)
            return play(db, lesson_id, seat_id, beat, request_id, version_id)
        case 'GET', '/monitor/receipts':
            lesson_id, seat_id, request_id = _required(args, 'lesson_id', 'seat_id', 'request_id')
            require_seat(require_lesson(db, lesson_id), seat_id)
            receipt = lookup_receipt(db, lesson_id, seat_id, require_id(request_id, 'request_id'))
            if receipt is None:
                raise RehearsalError('unknown_receipt', 404)
            return {'status': 'played', 'receipt': receipt.to_dict()}
        case 'POST', '/reviews':
            parameters = _required(args, 'lesson_id', 'review_id')
            return create_review(db, *parameters).to_dict()
        case 'GET', '/reviews':
            review_id, = _required(args, 'review_id')
            return read_review(db, review_id).to_dict()
        case _:
            raise RehearsalError('unknown_route', 404)


class _RehearsalServer(ThreadingHTTPServer):
    daemon_threads = False


def _serve(db_path: Path, port: int, dispatch) -> ThreadingHTTPServer:
    database_uri = db_path.as_uri() + '?mode=rw'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._respond('GET')

        def do_POST(self):
            self._respond('POST')

        def _body(self) -> dict:
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024 * 1024:
                    raise ValueError('invalid body length')
                body = json.loads(self.rfile.read(size).decode('utf-8'))
            except (UnicodeDecodeError, ValueError) as exc:
                raise RehearsalError('invalid_json') from exc
            if not isinstance(body, dict):
                raise RehearsalError('invalid_json_object')
            return body

        def _respond(self, method: str) -> None:
            try:
                target = urlsplit(self.path)
                if method == 'POST' and target.query:
                    raise RehearsalError('invalid_query')
                args = self._body() if method == 'POST' else _query_object(target.query)
                with closing(sqlite3.connect(database_uri, uri=True, timeout=10)) as db:
                    result = dispatch(db, method, target.path, args)
                status = 200
            except RehearsalError as exc:
                status, result = exc.status, {'error': exc.code}
            except ValueError:
                status, result = 400, {'error': 'invalid_request'}
            except sqlite3.Error as exc:
                self.log_error('database error: %s', exc)
                status, result = 503, {'error': 'storage_unavailable'}
            except Exception as exc:  # keep the loopback contract as JSON
                self.log_error('request error: %r', exc)
                status, result = 500, {'error': 'internal_error'}
            payload = json.dumps(result, ensure_ascii=True).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_request(self, code='-', size='-'):
            # Business callers handle statuses from the response.
            pass

    return _RehearsalServer(('127.0.0.1', port), Handler)


def serve_source(source_db: str | Path, monitor_db: str | Path, port: int = 0) -> ThreadingHTTPServer:
    source, desk = _distinct_paths(source_db, monitor_db)
    if not source.is_file() or not desk.is_file():
        raise ValueError('initialize source and monitor databases first')

    def dispatch(db, method, path, args):
        return _source_request(db, desk, method, path, args)

    return _serve(source, port, dispatch)


def serve_monitor(monitor_db: str | Path, port: int = 0) -> ThreadingHTTPServer:
    monitor = Path(monitor_db).resolve()
    if not monitor.is_file():
        raise ValueError('initialize the monitor database first')
    return _serve(monitor, port, _monitor_request)


def main() -> None:
    parser = argparse.ArgumentParser(description='Community dubbing rehearsal service')
    modes = parser.add_subparsers(dest='mode', required=True)
    initialize = modes.add_parser('init')
    initialize.add_argument('--source-db', required=True)
    initialize.add_argument('--monitor-db', required=True)
    source = modes.add_parser('source')
    source.add_argument('--db', required=True)
    source.add_argument('--monitor-db', required=True)
    source.add_argument('--port', type=int, default=8101)
    monitor = modes.add_parser('monitor')
    monitor.add_argument('--db', required=True)
    monitor.add_argument('--port', type=int, default=8102)
    args = parser.parse_args()
    if args.mode == 'init':
        init_rehearsal(args.source_db, args.monitor_db)
        return
    if args.mode == 'source':
        server = serve_source(args.db, args.monitor_db, args.port)
    else:
        server = serve_monitor(args.db, args.port)
    with server:
        print(f'{args.mode} listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
