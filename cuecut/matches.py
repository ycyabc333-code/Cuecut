from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

from .media import SECOND


MIN_KILLS = 12
PRE_ROLL = 30 * SECOND
POST_ROLL = 5 * SECOND


class Scene(StrEnum):
    SELECT = "select"
    PLAY = "play"
    SPECTATE = "spectate"
    RESULT = "result"
    RETURNING = "returning"
    LOBBY = "lobby"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Observation:
    time: int
    scene: Scene
    kills: int | None = None
    settlement: int | None = None
    start_hint: int | None = None


@dataclass(frozen=True)
class Rise:
    before: int
    after: int
    last_before: int
    first_after: int
    unshown_zero: bool = False


@dataclass(frozen=True)
class Kill:
    number: int
    time: int


@dataclass
class Match:
    start: int
    end: int
    end_cue: str
    total_kills: int | None
    kills_evidence: str
    status: str
    rises: list[Rise] = field(default_factory=list)


def stable_counts(readings: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Keep readings corroborated by the next or previous reading in the same POV."""
    confirmed = []
    for index, (time, count) in enumerate(readings):
        before = readings[max(index - 1, 0):index]
        after = readings[index + 1:index + 2]
        if any(value == count and abs(when - time) <= 2 * SECOND
               for when, value in before + after):
            confirmed.append((time, count))
    return confirmed


def counter_rises(readings: list[tuple[int, int]]) -> list[Rise]:
    rises = []
    previous = None
    for time, count in stable_counts(readings):
        if previous is not None:
            last_time, last_count = previous
            if count < last_count:
                continue
            if count > last_count:
                rises.append(Rise(last_count, count, last_time, time))
        previous = time, count
    return rises


def summarize(start: int, end: int, cue: str, observations: list[Observation]) -> Match:
    # Break counter sequences across view changes. A teammate's running total
    # must never become a baseline for an increment on the streamer's POV.
    sequences: list[list[tuple[int, int]]] = [[]]
    for observation in observations:
        if observation.scene in {Scene.SPECTATE, Scene.RESULT, Scene.RETURNING}:
            if sequences[-1]:
                sequences.append([])
        elif observation.scene == Scene.PLAY and observation.kills is not None:
            sequences[-1].append((observation.time, observation.kills))

    rises = [
        rise for sequence in sequences for rise in counter_rises(sequence)
    ]
    stable = [
        item for sequence in sequences for item in stable_counts(sequence)
    ]
    if stable and stable[0][1] == 1:
        first_time, _ = stable[0]
        opening = [observation for observation in observations if observation.time < first_time]
        if any(observation.scene == Scene.PLAY and observation.kills is None for observation in opening) and not any(
            observation.scene == Scene.SPECTATE for observation in opening
        ):
            # This HUD hides the skull counter before the first kill.
            rises.insert(0, Rise(0, 1, max(start, first_time - 12 * SECOND), first_time, True))
    votes = Counter(
        observation.settlement for observation in observations
        if observation.settlement is not None
    )
    result = next(
        (observation.time for observation in observations
         if observation.scene in {Scene.RESULT, Scene.RETURNING}),
        None,
    )
    total = None
    evidence = "unconfirmed"
    if votes:
        winner, votes_for_winner = votes.most_common(1)[0]
        if votes_for_winner > sum(votes.values()) - votes_for_winner:
            total, evidence = winner, "personal_settlement"
    elif stable and result is not None:
        last_time, last_count = stable[-1]
        witness = next((observation for observation in observations
                        if observation.scene == Scene.SPECTATE and last_time < observation.time < result), None)
        if 0 <= result - last_time <= 5 * SECOND and (
            witness is None or result - witness.time <= int(1.5 * SECOND)
        ):
            total, evidence = last_count, "terminal_personal_hud"

    # A confirmed personal HUD value of 12 already proves that the threshold
    # was met, even if a subsequent result screen was unavailable.
    maximum = max((count for _, count in stable), default=0)
    if total is not None and maximum > total:
        total, evidence = None, "conflicting_totals"
    elif total is not None and stable and result is not None:
        last_time, last_count = stable[-1]
        if last_count < total and 0 <= result - last_time <= 5 * SECOND and not any(
            observation.scene == Scene.SPECTATE and last_time < observation.time < result
            for observation in observations
        ):
            # The victory animation can replace the HUD before a new value
            # becomes stable at the coarse sample rate. Inspect the raw frames.
            rises.append(Rise(last_count, total, last_time, result))

    if cue == "incomplete" or evidence == "conflicting_totals":
        status = "review"
    elif total is not None:
        status = "keep" if total >= MIN_KILLS else "skip"
    elif maximum >= MIN_KILLS:
        status, evidence = "keep", "personal_hud_at_least_12"
    else:
        status = "review"
    return Match(start, end, cue, total, evidence, status, rises)


def find_matches(observations: list[Observation], scan_end: int) -> list[Match]:
    matches = []
    active: list[Observation] = []
    played = False
    ended = False
    returning = None
    for observation in observations:
        scene = observation.scene
        if scene == Scene.SELECT:
            if played:
                cue = "next_select" if ended else "incomplete"
                start = active[0].start_hint or active[0].time
                matches.append(summarize(start, returning or observation.time, cue, active))
                active, played, ended, returning = [], False, False, None
            if not active:
                active = [observation]
            continue
        if not active:
            continue
        if scene == Scene.LOBBY:
            if played:
                start = active[0].start_hint or active[0].time
                matches.append(summarize(start, returning or observation.time, scene.value, active))
            active, played, ended, returning = [], False, False, None
            continue
        if scene == Scene.RETURNING and played and returning is None:
            returning = observation.time
            ended = True
        if scene in {Scene.PLAY, Scene.SPECTATE}:
            played = True
        if scene == Scene.RESULT and played:
            ended = True
        active.append(observation)

    if played:
        start = active[0].start_hint or active[0].time
        cue = "returning" if returning else "incomplete"
        matches.append(summarize(start, returning or scan_end, cue, active))
    return matches


def clip_window(match: Match, kill: Kill) -> tuple[int, int]:
    return max(match.start, kill.time - PRE_ROLL), min(match.end, kill.time + POST_ROLL)
