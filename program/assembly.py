from dataclasses import dataclass

from intake.alignment import BeatAlignment
from session.catalog import Lesson


@dataclass(frozen=True)
class FrameSource:
    source: str
    take: str
    sample: int


@dataclass(frozen=True)
class ProgramFrame:
    frame_id: str
    lesson_id: str
    beat: int
    issue_order: int
    sources: tuple[FrameSource, ...]


def frame_identity(lesson_id: str, beat: int) -> str:
    return f'{lesson_id}:{beat}'


def assemble_frame(
    lesson: Lesson, beat: int, issue_order: int, alignment: BeatAlignment,
) -> ProgramFrame:
    if alignment.missing_sources:
        raise ValueError('cannot assemble an incomplete beat')
    sources = tuple(FrameSource(item.source, item.take, item.sample) for item in alignment.samples)
    return ProgramFrame(frame_identity(lesson.lesson_id, beat), lesson.lesson_id, beat,
                        issue_order, sources)
