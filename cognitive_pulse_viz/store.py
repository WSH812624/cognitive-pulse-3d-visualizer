"""Thread-safe cognitive pulse store, run history diff engine, marks log, and SSE fan-out."""

import json
import os
import queue
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from cognitive_pulse_viz.protocol import (
    DEFAULT_DISCLAIMER,
    NODE_LABELS,
    accumulate_node_totals,
    compute_run_diff,
    evaluate_lighting_policy,
    normalize_pulse_event,
    resolve_node_id,
    sanitize_note,
)


class CognitivePulseStore:
    """In-memory event ring buffer + run comparator + marks persistence + SSE broker."""

    def __init__(
        self,
        *,
        max_events: int = 500,
        max_runs: int = 25,
        marks_path: Optional[Path] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._events: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        self._runs: Deque[Dict[str, Any]] = deque(maxlen=max_runs)
        self._marks: List[Dict[str, Any]] = []
        self._subscribers: Set[queue.Queue] = set()
        self._marks_path = Path(marks_path) if marks_path else None
        self._active_run: Optional[Dict[str, Any]] = None
        if self._marks_path and self._marks_path.is_file():
            self._load_marks()

    def _load_marks(self) -> None:
        assert self._marks_path is not None
        try:
            for line in self._marks_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                if isinstance(item, dict) and resolve_node_id(item.get("node")):
                    self._marks.append(item)
        except Exception:
            pass

    def _append_mark_disk(self, record: Dict[str, Any]) -> None:
        if not self._marks_path:
            return
        self._marks_path.parent.mkdir(parents=True, exist_ok=True)
        with self._marks_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        if os.name != "nt":
            try:
                os.chmod(self._marks_path, 0o600)
            except OSError:
                pass

    def _broadcast(self, event: Dict[str, Any]) -> None:
        dead: List[queue.Queue] = []
        for sub in list(self._subscribers):
            try:
                sub.put_nowait(event)
            except queue.Full:
                try:
                    sub.get_nowait()
                    sub.put_nowait(event)
                except Exception:
                    dead.append(sub)
            except Exception:
                dead.append(sub)
        for sub in dead:
            self._subscribers.discard(sub)

    def _ensure_active_run(self, thread_id: str, ts_ms: int, question: str = "") -> Dict[str, Any]:
        if self._active_run is None or self._active_run.get("threadId") != thread_id:
            run = {
                "runId": f"run-{ts_ms}-{uuid.uuid4().hex[:6]}",
                "threadId": thread_id,
                "startedAt": ts_ms,
                "question": sanitize_note(question, max_len=240),
                "suppressed": False,
                "suppressionReason": "",
                "events": [],
                "totals": {},
            }
            self._runs.append(run)
            self._active_run = run
        return self._active_run

    def start_run(
        self,
        text: str,
        *,
        thread_id: str = "default",
        source: str = "user",
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Begin a new cognitive trace run and broadcast a 'question' event."""
        ts_ms = int(now_ms if now_ms is not None else time.time() * 1000)
        tid = str(thread_id or "default").strip() or "default"
        clean_text = sanitize_note(text, max_len=240)
        evt = {
            "eventId": f"ask-{ts_ms}-{uuid.uuid4().hex[:8]}",
            "type": "question",
            "threadId": tid,
            "ts": ts_ms,
            "text": clean_text,
            "source": sanitize_note(source, max_len=64),
            "disclaimer": DEFAULT_DISCLAIMER,
        }
        with self._lock:
            run = {
                "runId": f"run-{ts_ms}-{uuid.uuid4().hex[:6]}",
                "threadId": tid,
                "startedAt": ts_ms,
                "question": clean_text,
                "suppressed": False,
                "suppressionReason": "",
                "events": [],
                "totals": {},
            }
            self._runs.append(run)
            self._active_run = run
            self._events.append(evt)
            self._broadcast(evt)
        return evt

    def emit_pulse(
        self,
        payload: Dict[str, Any],
        *,
        default_thread_id: str = "default",
        default_source: str = "openjiuwen",
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Validate, normalize, record, and broadcast a pulse or suppression event."""
        evt = normalize_pulse_event(
            payload,
            default_thread_id=default_thread_id,
            default_source=default_source,
            now_ms=now_ms,
        )
        with self._lock:
            run = self._ensure_active_run(evt["threadId"], evt["ts"])
            if evt["type"] == "suppress":
                run["suppressed"] = True
                run["suppressionReason"] = evt["suppressionReason"]
                run["events"] = []
                run["totals"] = {}
            else:
                run["suppressed"] = False
                run["suppressionReason"] = ""
                run["events"].append(evt)
                run["totals"] = accumulate_node_totals(run["events"])
            self._events.append(evt)
            self._broadcast(evt)
        return evt

    def emit_batch(
        self,
        events: List[Dict[str, Any]],
        *,
        default_thread_id: str = "default",
        default_source: str = "openjiuwen",
    ) -> List[Dict[str, Any]]:
        return [
            self.emit_pulse(item, default_thread_id=default_thread_id, default_source=default_source)
            for item in events
        ]

    def suppress(
        self,
        reason: str = "safety_pause",
        *,
        note: str = "",
        thread_id: str = "default",
        source: str = "guardrail",
    ) -> Dict[str, Any]:
        policy = evaluate_lighting_policy(suppression_reason=reason, safety_pause=(reason == "safety_pause"))
        effective = policy["suppressionReason"] or "safety_pause"
        return self.emit_pulse(
            {
                "threadId": thread_id,
                "suppressionReason": effective,
                "note": note or f"安全抑制触发：{effective}",
                "source": source,
            },
            default_thread_id=thread_id,
            default_source=source,
        )

    def add_mark(
        self,
        node: str,
        text: str,
        *,
        thread_id: str = "default",
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        node_id = resolve_node_id(node)
        if not node_id:
            raise ValueError(f"Unknown cognitive node for mark: {node!r}")
        ts_ms = int(now_ms if now_ms is not None else time.time() * 1000)
        tid = str(thread_id or "default").strip() or "default"
        clean_text = sanitize_note(text, max_len=300)
        if not clean_text:
            raise ValueError("Mark text cannot be empty.")
        record = {
            "eventId": f"mark-{ts_ms}-{uuid.uuid4().hex[:8]}",
            "type": "mark",
            "threadId": tid,
            "ts": ts_ms,
            "node": node_id,
            "label": NODE_LABELS[node_id],
            "text": clean_text,
        }
        with self._lock:
            self._marks.append(record)
            self._append_mark_disk(record)
            self._events.append(record)
            self._broadcast(record)
        return record

    def get_state(self, *, thread_id: str = "", after: str = "", limit: int = 80) -> Dict[str, Any]:
        with self._lock:
            items = list(self._events)
            marks = list(self._marks)
        if thread_id:
            items = [e for e in items if e.get("threadId") == thread_id]
            marks = [m for m in marks if m.get("threadId") == thread_id]
        gap = False
        if after:
            idx = next((i for i, e in enumerate(items) if e.get("eventId") == after), None)
            if idx is None:
                gap = bool(items)
            else:
                items = items[idx + 1 :]
        if limit > 0 and len(items) > limit:
            items = items[-limit:]
        return {
            "recent": items,
            "marks": marks[-50:],
            "gap": gap,
            "disclaimer": DEFAULT_DISCLAIMER,
        }

    def get_runs(self, *, thread_id: str = "") -> Dict[str, Any]:
        with self._lock:
            runs = list(self._runs)
        if thread_id:
            runs = [r for r in runs if r.get("threadId") == thread_id]
        current = runs[-1] if runs else None
        previous = runs[-2] if len(runs) >= 2 else None
        diff = (
            compute_run_diff(current["totals"], previous["totals"])
            if current and previous and not current.get("suppressed")
            else []
        )
        return {
            "count": len(runs),
            "current": current,
            "previous": previous,
            "diff": diff,
            "runs": runs[-10:],
            "disclaimer": DEFAULT_DISCLAIMER,
        }

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._runs.clear()
            self._active_run = None


import sys

_STORE_ATTR = "_cognitive_pulse_viz_default_store"
_DEFAULT_STORE_LOCK = threading.Lock()


def get_default_store() -> CognitivePulseStore:
    """Return a single process-wide store shared even across isolated dynamic module loads."""
    with _DEFAULT_STORE_LOCK:
        store = getattr(sys, _STORE_ATTR, None)
        if store is None:
            store = CognitivePulseStore()
            setattr(sys, _STORE_ATTR, store)
        return store
