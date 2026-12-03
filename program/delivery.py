from dataclasses import asdict

from program.assembly import FrameSource, ProgramFrame, frame_identity
from session.catalog import RehearsalError, require_id


def encode_frame(frame: ProgramFrame) -> dict:
    return {
        'frame_id': frame.frame_id,
        'lesson_id': frame.lesson_id,
        'beat': frame.beat,
        'issue_order': frame.issue_order,
        'sources': [asdict(item) for item in frame.sources],
    }


def decode_frame(payload: object) -> ProgramFrame:
    if not isinstance(payload, dict) or payload.keys() != {
        'frame_id', 'lesson_id', 'beat', 'issue_order', 'sources',
    }:
        raise RehearsalError('invalid_frame')
    lesson_id = require_id(payload['lesson_id'], 'lesson_id')
    frame_id = payload['frame_id']
    beat = payload['beat']
    order = payload['issue_order']
    sources = payload['sources']
    if (type(beat) is not int or type(order) is not int or order < 1
            or frame_id != frame_identity(lesson_id, beat)
            or not isinstance(sources, list) or len(sources) != 3):
        raise RehearsalError('invalid_frame')
    decoded = []
    for item in sources:
        if (not isinstance(item, dict) or item.keys() != {'source', 'take', 'sample'}
                or type(item['sample']) is not int):
            raise RehearsalError('invalid_frame_source')
        decoded.append(FrameSource(require_id(item['source'], 'source'),
                                   require_id(item['take'], 'take'), item['sample']))
    return ProgramFrame(frame_id, lesson_id, beat, order, tuple(decoded))
