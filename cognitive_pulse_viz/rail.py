"""openJiuwen AgentRail that maps agent lifecycle hooks to live 3D cognitive pulses."""

import json
import threading
import urllib.request
from typing import Any, Dict, Optional

from cognitive_pulse_viz.protocol import SUPPRESSION_REASONS, sanitize_note
from cognitive_pulse_viz.store import CognitivePulseStore, get_default_store

try:
    from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentRail
except Exception:  # pragma: no cover - standalone fallback when openjiuwen is absent
    AgentCallbackContext = Any  # type: ignore[misc,assignment]

    class AgentRail:  # type: ignore[no-redef]
        priority: int = 50


def _extract_attr_or_key(obj: Any, *names: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
    for name in names:
        val = getattr(obj, name, None)
        if val is not None:
            return val
    return None


def _extract_query_preview(ctx: Any) -> str:
    inputs = getattr(ctx, "inputs", None)
    raw = _extract_attr_or_key(inputs, "query", "text", "prompt", "message", "user_input")
    if raw is None and isinstance(inputs, str):
        raw = inputs
    return sanitize_note(raw or "", max_len=160)


def _extract_suppression(ctx: Any) -> Optional[str]:
    extra = getattr(ctx, "extra", None)
    if isinstance(extra, dict):
        if extra.get("safety_pause") or extra.get("crisis_pause"):
            return str(extra.get("suppression_reason") or "safety_pause")
        reason = str(extra.get("suppression_reason") or extra.get("status") or "").strip().lower()
        if reason in SUPPRESSION_REASONS:
            return reason
    inputs = getattr(ctx, "inputs", None)
    if isinstance(inputs, dict):
        if inputs.get("safety_pause"):
            return str(inputs.get("suppression_reason") or "safety_pause")
        reason = str(inputs.get("suppression_reason") or inputs.get("status") or "").strip().lower()
        if reason in SUPPRESSION_REASONS:
            return reason
    return None


def _extract_thread_id(ctx: Any, fallback: str) -> str:
    session = getattr(ctx, "session", None)
    sid = _extract_attr_or_key(session, "session_id", "thread_id", "id")
    if sid:
        return str(sid)
    extra = getattr(ctx, "extra", None)
    if isinstance(extra, dict) and extra.get("thread_id"):
        return str(extra["thread_id"])
    return fallback


class CognitivePulseVisualizerRail(AgentRail):
    """Non-blocking AgentRail that streams cognitive telemetry pulses to the 3D visualizer."""

    priority: int = 80

    def __init__(
        self,
        *,
        store: Optional[CognitivePulseStore] = None,
        endpoint_url: Optional[str] = None,
        default_thread_id: str = "default",
        source: str = "openjiuwen-rail",
        http_timeout: float = 0.8,
        language: str = "cn",
    ) -> None:
        super().__init__()
        self.store = store or get_default_store()
        self.endpoint_url = endpoint_url.rstrip("/") if endpoint_url else None
        self.default_thread_id = default_thread_id
        self.source = source
        self.http_timeout = http_timeout
        self.language = language

    def _post_async(self, route: str, payload: Dict[str, Any]) -> None:
        if not self.endpoint_url:
            return
        url = f"{self.endpoint_url}{route}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        def _worker() -> None:
            try:
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=self.http_timeout):
                    pass
            except Exception:
                return

        threading.Thread(target=_worker, daemon=True).start()

    def _emit_safe(
        self,
        node: str,
        intensity: float,
        *,
        note: str,
        thread_id: str,
        mode: str = "runtime",
    ) -> None:
        payload = {
            "threadId": thread_id,
            "node": node,
            "intensity": intensity,
            "note": note,
            "source": self.source,
            "mode": mode,
        }
        try:
            self.store.emit_pulse(payload, default_thread_id=thread_id, default_source=self.source)
        except Exception:
            pass
        self._post_async("/api/mine/event", payload)

    def _suppress_safe(self, reason: str, *, note: str, thread_id: str) -> None:
        payload = {
            "threadId": thread_id,
            "reason": reason,
            "note": note,
            "source": self.source,
        }
        try:
            self.store.suppress(reason=reason, note=note, thread_id=thread_id, source=self.source)
        except Exception:
            pass
        self._post_async("/api/mine/suppress", payload)

    async def before_invoke(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        suppressed = _extract_suppression(ctx)
        if suppressed:
            self._suppress_safe(suppressed, note=f"入站触发安全抑制：{suppressed}", thread_id=thread_id)
            return
        query = _extract_query_preview(ctx)
        try:
            self.store.start_run(query or "Agent invocation", thread_id=thread_id, source=self.source)
        except Exception:
            pass
        self._post_async(
            "/api/mine/ask",
            {"threadId": thread_id, "text": query or "Agent invocation", "source": self.source},
        )
        self._emit_safe(
            "perception",
            0.90,
            note=f"接收用户输入：{query}" if query else "接收用户输入",
            thread_id=thread_id,
        )

    async def before_model_call(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        suppressed = _extract_suppression(ctx)
        if suppressed:
            self._suppress_safe(suppressed, note=f"模型调用前触发安全抑制：{suppressed}", thread_id=thread_id)
            return
        inputs = getattr(ctx, "inputs", None)
        messages = _extract_attr_or_key(inputs, "messages")
        if isinstance(messages, list) and len(messages) > 2:
            self._emit_safe("memory", 0.72, note=f"上下文记忆回放（{len(messages)} 条消息）", thread_id=thread_id)
        self._emit_safe("reason", 0.95, note="模型推演与路径规划", thread_id=thread_id)

    async def after_model_call(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        suppressed = _extract_suppression(ctx)
        if suppressed:
            self._suppress_safe(suppressed, note=f"模型返回后触发安全抑制：{suppressed}", thread_id=thread_id)
            return
        self._emit_safe("reflect", 0.68, note="输出校验与元认知复盘", thread_id=thread_id)

    async def before_tool_call(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        inputs = getattr(ctx, "inputs", None)
        tool_name = _extract_attr_or_key(inputs, "tool_name", "name") or "tool"
        self._emit_safe("tools", 0.92, note=f"调用工具：{sanitize_note(tool_name, max_len=80)}", thread_id=thread_id)

    async def after_tool_call(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        inputs = getattr(ctx, "inputs", None)
        tool_name = _extract_attr_or_key(inputs, "tool_name", "name") or "tool"
        self._emit_safe(
            "reason",
            0.78,
            note=f"工具结果回灌推理：{sanitize_note(tool_name, max_len=80)}",
            thread_id=thread_id,
        )

    async def after_invoke(self, ctx: AgentCallbackContext) -> None:
        thread_id = _extract_thread_id(ctx, self.default_thread_id)
        suppressed = _extract_suppression(ctx)
        if suppressed:
            self._suppress_safe(suppressed, note=f"结束阶段触发安全抑制：{suppressed}", thread_id=thread_id)
            return
        self._emit_safe("language", 0.75, note="组织自然语言表达", thread_id=thread_id)
        self._emit_safe("output", 0.92, note="完成本轮回复输出", thread_id=thread_id)
