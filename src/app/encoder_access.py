"""May this station ask the camera's encoder (camera 2, «Зона», the picture's settings, the gain, the refresh wave) now.

A camera's agent takes an encoder request from its pilot's station only; one that looks on gets no answer at all. So its
timers used to ask the pilot's camera in vain every few seconds, and each question without an answer held the next ones
up. Asked before every such request; from the moment the controls come here the timers go on by themselves."""

from __future__ import annotations


def only_looks(agent) -> bool:
    """This station reads the agent of a camera another one flies (camera_agent.readOnly)."""
    return bool(getattr(agent, "readOnly", False))


def may_ask(agent, host) -> bool:
    return bool(host) and bool(agent.runs_ours_at(host)) and not only_looks(agent)
