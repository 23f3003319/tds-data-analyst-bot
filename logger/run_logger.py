import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RunLogger:
    """Append-only JSONL run log; one object per line."""

    def __init__(self, logs_dir: Path, run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex
        self.path = logs_dir / f"{self.run_id}.jsonl"
        self._write(
            {
                "type": "run_start",
                "run_id": self.run_id,
                "timestamp": _now(),
            }
        )

    def log(self, event_type: str, **payload: Any) -> None:
        self._write({"type": event_type, "timestamp": _now(), **payload})

    def url(self, base_url: str) -> str:
        return f"{base_url.rstrip('/')}/runs/{self.run_id}.jsonl"

    def _write(self, record: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
