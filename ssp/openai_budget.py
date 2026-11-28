"""One count of OpenAI requests per run (one process), with a hard cap.

Every place that sends a request to OpenAI calls `spend` first: the visual model
(ssp/visual_model.py, used by tools/enrich_ladder.py and by tools/run_patrol.py --vision),
the team's main.py, and tools/run_patrol.py for the Java label reader, whose requests are made
in a Java process and are therefore counted at their worst case before it starts.

Fails when: a request is sent by code that does not call `spend` (the Java `label` command run
by hand, a new script), or when the same work is split over several runs: the count is per
process, nothing is remembered on disk."""
from __future__ import annotations

OPENAI_REQUEST_CAP = 10          # requests per run. A cost guard, not a measured need. CONFIRM

_spent = 0
log: list[tuple[int, str]] = []  # (requests, what for), in the order they were allowed


class CapReached(RuntimeError):
    """The next request would go over OPENAI_REQUEST_CAP. Nothing was sent."""


def spent() -> int:
    return _spent


def remaining() -> int:
    return OPENAI_REQUEST_CAP - _spent


def spend(requests: int, what: str) -> None:
    """Call before sending. Raises CapReached, and counts nothing, if the cap would be passed."""
    global _spent
    if _spent + requests > OPENAI_REQUEST_CAP:
        raise CapReached(f"OpenAI request cap reached ({_spent} of {OPENAI_REQUEST_CAP} used, {requests} more needed): "
                         f"not sent: {what}")
    _spent += requests
    log.append((requests, what))


def reset() -> None:
    """For tests."""
    global _spent
    _spent = 0
    log.clear()
