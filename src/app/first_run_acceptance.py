"""Deterministic acceptance contract for the normal first-run journey.

The station starts within the time budget, shows its devices (also an empty list) and shows no raw technical
message and asks for no manual configuration or terminal.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Any, Callable, Iterable, Mapping

STAGES = ("launch", "discovery", "window-visible", "devices", "operation")
TECHNICAL_MARKERS = (
    "traceback",
    "exception",
    "connection refused",
    "socket error",
    "rtsp timeout",
    "ssh transport",
    "errno",
    "stack trace",
)


@dataclass(frozen=True)
class AcceptanceResult:
    status: str
    elapsedMs: int
    stage: str
    reasonCode: str
    deviceCount: int
    manualConfigRequired: bool
    technicalMessageExposed: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "elapsedMs": self.elapsedMs,
            "stage": self.stage,
            "reasonCode": self.reasonCode,
            "deviceCount": self.deviceCount,
            "manualConfigRequired": self.manualConfigRequired,
            "technicalMessageExposed": self.technicalMessageExposed,
        }


def _technical_message(messages: Iterable[Any]) -> bool:
    text = " ".join(str(item).lower() for item in messages if item is not None)
    return any(marker in text for marker in TECHNICAL_MARKERS)


def evaluate_first_run(
    snapshot: Mapping[str, Any] | None,
    *,
    elapsed_ms: int,
    deadline_ms: int = 10_000,
) -> AcceptanceResult:
    data = snapshot if isinstance(snapshot, Mapping) else {}
    stage = data.get("stage") if data.get("stage") in STAGES else "launch"
    devices = data.get("devices") if isinstance(data.get("devices"), (list, tuple)) else ()
    manual = bool(data.get("manualConfigRequired", False) or data.get("terminalRequired", False))
    technical = _technical_message(data.get("messages", ()))

    reason = "first-run-accepted"
    status = "accepted"
    failed_stage = stage
    if elapsed_ms > deadline_ms:
        status, reason = "rejected", "understandable-state-timeout"
        failed_stage = "window-visible"
    elif manual:
        status, reason = "rejected", "manual-configuration-required"
    elif technical:
        status, reason = "rejected", "technical-message-exposed"

    return AcceptanceResult(
        status=status,
        elapsedMs=max(0, int(elapsed_ms)),
        stage=failed_stage,
        reasonCode=reason,
        deviceCount=len(devices),
        manualConfigRequired=manual,
        technicalMessageExposed=technical,
    )


def run_first_run_acceptance(
    snapshot_provider: Callable[[], Mapping[str, Any]],
    *,
    clock: Callable[[], float] = monotonic,
    deadline_ms: int = 10_000,
) -> dict[str, Any]:
    started = clock()
    snapshot = snapshot_provider()
    elapsed_ms = round((clock() - started) * 1000)
    return evaluate_first_run(snapshot, elapsed_ms=elapsed_ms, deadline_ms=deadline_ms).as_dict()
