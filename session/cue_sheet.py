from dataclasses import dataclass

from session.script import ScriptDraft


BACKING = 'backing'


@dataclass(frozen=True)
class CueSheet:
    first_beat: int
    last_beat: int
    microphones: tuple[str, str]

    def contains(self, beat: object) -> bool:
        return type(beat) is int and self.first_beat <= beat <= self.last_beat

    def source_order(self) -> tuple[str, str, str]:
        return (BACKING, *self.microphones)


def compile_cue_sheet(draft: ScriptDraft, microphones: tuple[str, str]) -> CueSheet:
    first, last = draft.first_beat, draft.last_beat
    if (type(first) is not int or type(last) is not int
            or not -(2**63) <= first <= last < 2**63
            or last - first + 1 != len(draft.backing_samples)
            or any(type(sample) is not int for sample in draft.backing_samples)):
        raise ValueError('invalid cue span or backing draft')
    return CueSheet(first, last, microphones)
