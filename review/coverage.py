from dataclasses import dataclass

from session.cue_sheet import CueSheet


@dataclass(frozen=True)
class SeatCoverage:
    missing_beats: tuple[int, ...]
    received_unplayed_beats: tuple[int, ...]


def calculate_coverage(
    cue: CueSheet, played_beats: tuple[int, ...], received_beats: tuple[int, ...],
) -> SeatCoverage:
    played = set(played_beats)
    received = set(received_beats)
    missing = tuple(beat for beat in range(cue.first_beat, cue.last_beat + 1) if beat not in played)
    return SeatCoverage(missing, tuple(beat for beat in missing if beat in received))
