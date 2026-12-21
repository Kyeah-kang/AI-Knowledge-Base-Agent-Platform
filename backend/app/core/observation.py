"""Opt-in, instance-scoped observations; never writes prompts to application logs."""

import json
from typing import Any, Protocol


class Observer(Protocol):
    def record(self, stage: str, payload: dict[str, Any]) -> None: ...


class Capture:
    """Store serialized snapshots so callers cannot mutate earlier observations."""

    def __init__(self) -> None:
        self._snapshots: list[str] = []

    def record(self, stage: str, payload: dict[str, Any]) -> None:
        self._snapshots.append(json.dumps({"stage": stage, **payload}, ensure_ascii=False))

    @property
    def events(self) -> list[dict[str, Any]]:
        return [json.loads(snapshot) for snapshot in self._snapshots]


def observe(owner: Any, stage: str, **payload: Any) -> None:
    observer = getattr(owner, "observer", None)
    if observer is not None:
        observer.record(stage, payload)
