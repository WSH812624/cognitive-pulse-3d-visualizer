"""openJiuwen Tool classes for emitting 3D cognitive pulses, diffing runs, and starting the viewer."""

from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional

from cognitive_pulse_viz.protocol import DEFAULT_DISCLAIMER, VALID_NODES
from cognitive_pulse_viz.server import get_default_server, start_visualizer_server
from cognitive_pulse_viz.store import CognitivePulseStore, get_default_store

try:
    from openjiuwen.core.foundation.tool import Tool, ToolCard
    from openjiuwen.core.foundation.tool.schema import ToolOutput
except Exception:  # pragma: no cover - standalone fallback when openjiuwen is absent
    class ToolCard:  # type: ignore[no-redef]
        def __init__(self, **kwargs: Any) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)

    class ToolOutput:  # type: ignore[no-redef]
        def __init__(self, success: bool = True, data: Any = None, error: Optional[str] = None) -> None:
            self.success = success
            self.data = data
            self.error = error

    class Tool:  # type: ignore[no-redef]
        def __init__(self, card: ToolCard) -> None:
            self._card = card

        @property
        def card(self) -> ToolCard:
            return self._card


class EmitCognitivePulseTool(Tool):
    """Emit a cognitive pulse or safety suppression event to the 3D visualizer."""

    def __init__(self, store: Optional[CognitivePulseStore] = None, language: str = "cn") -> None:
        self._store = store or get_default_store()
        self._language = language
        super().__init__(
            card=ToolCard(
                id="emit_cognitive_pulse",
                name="emit_cognitive_pulse",
                description=(
                    "向 3D 智能体认知脉冲可视化器推送单条节点脉冲或安全抑制事件。"
                    f"合法节点：{', '.join(VALID_NODES)}。遇到 refused/withdrawn/overturned/safety_pause 时自动熄灯。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "node": {
                            "type": "string",
                            "description": f"认知节点名称，可选：{', '.join(VALID_NODES)}",
                        },
                        "intensity": {
                            "type": "number",
                            "description": "点亮强度 0.0~1.0，默认 0.85",
                        },
                        "note": {
                            "type": "string",
                            "description": "展示在历程中的简短说明（自动脱敏密钥）",
                        },
                        "thread_id": {
                            "type": "string",
                            "description": "会话线程 ID，默认 default",
                        },
                        "suppression_reason": {
                            "type": "string",
                            "description": "可选安全抑制原因（如 safety_pause/refused/withdrawn/overturned），触发后立刻清空高亮",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: Dict[str, Any], **kwargs: Any) -> ToolOutput:
        data = dict(inputs or {})
        try:
            evt = self._store.emit_pulse(data, default_source="openjiuwen-tool")
            return ToolOutput(success=True, data={"event": evt, "disclaimer": DEFAULT_DISCLAIMER})
        except ValueError as exc:
            return ToolOutput(success=False, data=None, error=str(exc))

    async def stream(self, inputs: Dict[str, Any], **kwargs: Any) -> AsyncIterator[ToolOutput]:
        yield await self.invoke(inputs, **kwargs)


class CompareCognitiveRunsTool(Tool):
    """Compare cognitive activity totals between the current run and the previous run."""

    def __init__(self, store: Optional[CognitivePulseStore] = None, language: str = "cn") -> None:
        self._store = store or get_default_store()
        self._language = language
        super().__init__(
            card=ToolCard(
                id="compare_cognitive_runs",
                name="compare_cognitive_runs",
                description="对比当前运行与上一次运行的各认知节点累计脉冲差异，并返回历程摘要与用户标记。",
                input_params={
                    "type": "object",
                    "properties": {
                        "thread_id": {
                            "type": "string",
                            "description": "可选会话线程 ID，留空则对比最近两次全局历程",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: Dict[str, Any], **kwargs: Any) -> ToolOutput:
        thread_id = str((inputs or {}).get("thread_id") or "")
        runs = self._store.get_runs(thread_id=thread_id)
        state = self._store.get_state(thread_id=thread_id, limit=20)
        return ToolOutput(
            success=True,
            data={
                "run_count": runs["count"],
                "diff": runs["diff"],
                "current": runs["current"],
                "previous": runs["previous"],
                "marks": state["marks"],
                "disclaimer": DEFAULT_DISCLAIMER,
            },
        )

    async def stream(self, inputs: Dict[str, Any], **kwargs: Any) -> AsyncIterator[ToolOutput]:
        yield await self.invoke(inputs, **kwargs)


class VisualizerServerTool(Tool):
    """Start or inspect the local loopback 3D Cognitive Pulse Visualizer HTTP+SSE server."""

    def __init__(self, store: Optional[CognitivePulseStore] = None, language: str = "cn") -> None:
        self._store = store or get_default_store()
        self._language = language
        super().__init__(
            card=ToolCard(
                id="start_cognitive_visualizer",
                name="start_cognitive_visualizer",
                description="启动或查询本地 127.0.0.1 3D 认知脉冲可视化服务（离线 Three.js + SSE，默认纯 MIT 程序化双半球壳）。",
                input_params={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "description": "操作类型：start（启动/复用，默认）、status（查询状态）、stop（停止本地服务）",
                        },
                        "port": {
                            "type": "integer",
                            "description": "监听端口，默认 8134（设为 0 自动分配空闲端口）",
                        },
                        "mesh_dir": {
                            "type": "string",
                            "description": "可选：用户本地自备的 OBJ 网格目录路径（插件本身不附带第三方 CC BY-SA 网格）",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: Dict[str, Any], **kwargs: Any) -> ToolOutput:
        data = dict(inputs or {})
        action = str(data.get("action") or "start").strip().lower()
        existing = get_default_server()

        if action == "stop":
            if existing is not None and existing.is_running:
                existing.stop()
            return ToolOutput(
                success=True,
                data={"running": False, "action": "stop", "disclaimer": DEFAULT_DISCLAIMER},
            )

        if action == "status":
            if existing is None or not existing.is_running:
                return ToolOutput(
                    success=True,
                    data={"running": False, "url": None, "disclaimer": DEFAULT_DISCLAIMER},
                )
            return ToolOutput(
                success=True,
                data={
                    "url": existing.url,
                    "port": existing.port,
                    "running": True,
                    "shell": existing._mesh_manifest(),
                    "disclaimer": DEFAULT_DISCLAIMER,
                },
            )

        raw_port = data.get("port", 8134)
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            return ToolOutput(success=False, data=None, error=f"Invalid port: {raw_port!r}")
        raw_mesh_dir = data.get("mesh_dir")
        mesh_dir = Path(str(raw_mesh_dir)) if raw_mesh_dir else None

        if existing is not None and existing.is_running:
            srv = existing
        else:
            srv = start_visualizer_server(port=port, mesh_dir=mesh_dir, store=self._store)

        return ToolOutput(
            success=True,
            data={
                "url": srv.url,
                "port": srv.port,
                "running": srv.is_running,
                "shell": srv._mesh_manifest(),
                "disclaimer": DEFAULT_DISCLAIMER,
            },
        )

    async def stream(self, inputs: Dict[str, Any], **kwargs: Any) -> AsyncIterator[ToolOutput]:
        yield await self.invoke(inputs, **kwargs)
