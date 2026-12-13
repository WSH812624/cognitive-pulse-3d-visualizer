"""Canonical cognitive pulse schema, suppression-safe lighting policy, and run diffing."""

import math
import re
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

DEFAULT_DISCLAIMER = "智能体认知状态概念示意 · 非真实脑电/脑成像测量或临床诊断"

VALID_NODES = (
    "perception",
    "memory",
    "reason",
    "tools",
    "reflect",
    "output",
    "language",
    "self",
)

NODE_LABELS = {
    "perception": "感 知",
    "memory": "记 忆",
    "reason": "推 理",
    "tools": "工 具",
    "reflect": "反 思",
    "output": "输 出",
    "language": "语 言",
    "self": "自 我",
}

NODE_ALIASES = {
    "perceive": "perception",
    "input": "perception",
    "sense": "perception",
    "mem": "memory",
    "recall": "memory",
    "rag": "memory",
    "retrieval": "memory",
    "reasoning": "reason",
    "think": "reason",
    "plan": "reason",
    "model": "reason",
    "llm": "reason",
    "tool": "tools",
    "action": "tools",
    "exec": "tools",
    "reflection": "reflect",
    "review": "reflect",
    "audit": "reflect",
    "guard": "reflect",
    "response": "output",
    "reply": "output",
    "emit": "output",
    "lang": "language",
    "text": "language",
    "hub": "self",
    "session": "self",
    "meta": "self",
}

SUPPRESSION_REASONS = frozenset(
    {
        "refused",
        "withdrawn",
        "overturned",
        "safety_pause",
        "crisis_pause",
        "consent_revoked",
    }
)

LIGHTING_MODES = {
    "confirmed": "已核对确认层级示意 · 非脑测量",
    "cue": "明确线索触发示意 · 非脑测量",
    "runtime": "智能体生命周期实时遥测 · 非脑测量",
    "semantic": "语义模式概念示意 · 非脑测量",
    "local": "本地词面回退示意 · 非脑测量",
    "suppressed": "已因安全/撤回/拒认规则自动抑制点亮",
}

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-\.]{10,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|token)\s*[:=]\s*[A-Za-z0-9_\-\.]{10,}"),
)


def sanitize_note(text: Any, max_len: int = 240) -> str:
    """Strip control chars and redact obvious API secrets before UI broadcast."""
    raw = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    for pat in _SECRET_PATTERNS:
        raw = pat.sub("[REDACTED]", raw)
    if len(raw) > max_len:
        return raw[: max_len - 1].rstrip() + "…"
    return raw


def resolve_node_id(raw: Any) -> Optional[str]:
    """Normalize a node/stage/region identifier onto the 8 canonical cognitive nodes."""
    key = str(raw or "").strip().lower()
    if not key:
        return None
    if key in VALID_NODES:
        return key
    return NODE_ALIASES.get(key)


def clamp_intensity(value: Any, default: float = 0.85) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num):
        return default
    return round(max(0.0, min(1.0, num)), 4)


def evaluate_lighting_policy(
    *,
    suppression_reason: Optional[str] = None,
    status: Optional[str] = None,
    safety_pause: bool = False,
    mode: str = "runtime",
    steps: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Enforce MindTrace suppression-safe lighting rules.

    Whenever a turn is refused, withdrawn, overturned, consent-revoked, or under
    a safety pause, all visual steps MUST be cleared so the 3D scene never implies
    an unconfirmed or unsafe narrative.
    """
    reason = str(suppression_reason or "").strip().lower()
    st = str(status or "").strip().lower()
    if safety_pause and not reason:
        reason = "safety_pause"
    if not reason and st in SUPPRESSION_REASONS:
        reason = st

    if reason in SUPPRESSION_REASONS or safety_pause:
        effective_reason = reason or "safety_pause"
        return {
            "suppressed": True,
            "suppressionReason": effective_reason,
            "mode": "suppressed",
            "modeLabel": LIGHTING_MODES["suppressed"],
            "disclaimer": DEFAULT_DISCLAIMER,
            "steps": [],
        }

    normalized_mode = mode if mode in LIGHTING_MODES else "runtime"
    return {
        "suppressed": False,
        "suppressionReason": "",
        "mode": normalized_mode,
        "modeLabel": LIGHTING_MODES[normalized_mode],
        "disclaimer": DEFAULT_DISCLAIMER,
        "steps": list(steps or []),
    }


def normalize_pulse_event(
    payload: Dict[str, Any],
    *,
    default_thread_id: str = "default",
    default_source: str = "openjiuwen",
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Normalize an incoming event dict into the canonical SSE event contract."""
    ts_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    thread_id = str(payload.get("threadId") or payload.get("thread_id") or default_thread_id).strip() or "default"
    event_id = str(payload.get("eventId") or payload.get("event_id") or f"evt-{ts_ms}-{uuid.uuid4().hex[:8]}")

    policy = evaluate_lighting_policy(
        suppression_reason=payload.get("suppressionReason") or payload.get("suppression_reason"),
        status=payload.get("status"),
        safety_pause=bool(payload.get("safetyPause") or payload.get("safety_pause")),
        mode=str(payload.get("mode") or "runtime"),
    )
    if policy["suppressed"]:
        return {
            "eventId": event_id,
            "type": "suppress",
            "threadId": thread_id,
            "ts": ts_ms,
            "suppressionReason": policy["suppressionReason"],
            "mode": "suppressed",
            "modeLabel": policy["modeLabel"],
            "note": sanitize_note(payload.get("note") or f"安全抑制触发：{policy['suppressionReason']}"),
            "source": sanitize_note(payload.get("source") or default_source, max_len=64),
            "disclaimer": DEFAULT_DISCLAIMER,
        }

    raw_node = payload.get("node") or payload.get("stage") or payload.get("id") or payload.get("region")
    node_id = resolve_node_id(raw_node)
    if not node_id:
        raise ValueError(f"Unknown cognitive node: {raw_node!r}. Expected one of {VALID_NODES}.")

    raw_intensity = payload.get("intensity")
    if raw_intensity is None:
        raw_intensity = payload.get("value")
    if raw_intensity is None:
        raw_intensity = payload.get("activity")

    return {
        "eventId": event_id,
        "type": "event",
        "threadId": thread_id,
        "ts": ts_ms,
        "node": node_id,
        "label": NODE_LABELS[node_id],
        "intensity": clamp_intensity(raw_intensity, default=0.85),
        "note": sanitize_note(payload.get("note") or payload.get("reason") or ""),
        "source": sanitize_note(payload.get("source") or default_source, max_len=64),
        "mode": policy["mode"],
        "modeLabel": policy["modeLabel"],
        "disclaimer": DEFAULT_DISCLAIMER,
    }


def accumulate_node_totals(events: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """Sum event intensities per cognitive node for a single run."""
    totals: Dict[str, float] = {}
    for evt in events:
        if evt.get("type") != "event":
            continue
        node = resolve_node_id(evt.get("node"))
        if not node:
            continue
        totals[node] = round(totals.get(node, 0.0) + clamp_intensity(evt.get("intensity"), 0.0), 4)
    return totals


def compute_run_diff(
    current_totals: Dict[str, float],
    previous_totals: Dict[str, float],
    *,
    min_delta: float = 0.01,
) -> List[Dict[str, Any]]:
    """Compute sorted per-node deltas between current run and previous run."""
    keys = set(current_totals.keys()) | set(previous_totals.keys())
    diffs: List[Dict[str, Any]] = []
    for node in keys:
        cur = float(current_totals.get(node, 0.0))
        prev = float(previous_totals.get(node, 0.0))
        delta = round(cur - prev, 3)
        if abs(delta) < min_delta:
            continue
        diffs.append(
            {
                "node": node,
                "label": NODE_LABELS.get(node, node),
                "current": round(cur, 3),
                "previous": round(prev, 3),
                "delta": delta,
                "direction": "up" if delta > 0 else "down",
            }
        )
    diffs.sort(key=lambda item: (-abs(item["delta"]), item["node"]))
    return diffs
