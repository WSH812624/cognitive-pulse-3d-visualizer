"""Comprehensive test suite for cognitive-pulse-3d-visualizer."""

import asyncio
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from cognitive_pulse_viz.protocol import (
    DEFAULT_DISCLAIMER,
    SUPPRESSION_REASONS,
    VALID_NODES,
    compute_run_diff,
    evaluate_lighting_policy,
    normalize_pulse_event,
    sanitize_note,
)
from cognitive_pulse_viz.rail import CognitivePulseVisualizerRail
from cognitive_pulse_viz.server import VisualizerServer
from cognitive_pulse_viz.store import CognitivePulseStore
from cognitive_pulse_viz.tools import (
    CompareCognitiveRunsTool,
    EmitCognitivePulseTool,
    VisualizerServerTool,
)

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _http_json(url: str, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_license_hygiene_no_bundled_cc_by_sa_meshes():
    """Plugin package must be 100% pure MIT with zero bundled .obj meshes."""
    obj_files = list(PLUGIN_ROOT.rglob("*.obj"))
    assert obj_files == [], f"Unexpected .obj mesh bundled in MIT plugin: {obj_files}"

    manifest = json.loads((PLUGIN_ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["package_type"] == "plugin"
    assert manifest["license"] == "MIT"
    assert len(manifest["rails"]) == 1
    assert len(manifest["tools"]) == 3

    license_text = (PLUGIN_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "digin1/brain-threejs" in license_text

    notices = (PLUGIN_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "digin1/brain-threejs" in notices
    assert "mrdoob/three.js" in notices
    assert "CC BY-SA 3.0" in notices


def test_protocol_normalization_secret_redaction_and_suppression():
    assert "[REDACTED]" in sanitize_note("token sk-1234567890abcdef leaked")
    assert "sk-1234567890abcdef" not in sanitize_note("token sk-1234567890abcdef leaked")
    assert "[REDACTED]" in sanitize_note("ghp_abcdefghij1234567890")

    evt = normalize_pulse_event({"stage": "reasoning", "value": 1.8, "note": "Bearer secret_token_12345"})
    assert evt["type"] == "event"
    assert evt["node"] == "reason"
    assert evt["intensity"] == 1.0
    assert "[REDACTED]" in evt["note"]
    assert evt["disclaimer"] == DEFAULT_DISCLAIMER

    for reason in SUPPRESSION_REASONS:
        pol = evaluate_lighting_policy(suppression_reason=reason, steps=[{"node": "reason", "intensity": 0.9}])
        assert pol["suppressed"] is True
        assert pol["steps"] == []

        sup_evt = normalize_pulse_event({"node": "reason", "suppressionReason": reason})
        assert sup_evt["type"] == "suppress"
        assert sup_evt["suppressionReason"] == reason


def test_store_run_diff_suppression_and_marks_persistence(tmp_path: Path):
    marks_file = tmp_path / "marks.jsonl"
    store = CognitivePulseStore(marks_path=marks_file)

    store.start_run("Run 1", thread_id="t1")
    store.emit_pulse({"threadId": "t1", "node": "perception", "intensity": 0.9})
    store.emit_pulse({"threadId": "t1", "node": "reason", "intensity": 0.6})

    store.start_run("Run 2", thread_id="t1")
    store.emit_pulse({"threadId": "t1", "node": "perception", "intensity": 0.4})
    store.emit_pulse({"threadId": "t1", "node": "reason", "intensity": 1.0})
    store.emit_pulse({"threadId": "t1", "node": "tools", "intensity": 0.8})

    runs = store.get_runs(thread_id="t1")
    assert runs["count"] == 2
    diff_map = {d["node"]: d["delta"] for d in runs["diff"]}
    assert diff_map["tools"] == pytest.approx(0.8, abs=1e-3)
    assert diff_map["perception"] == pytest.approx(-0.5, abs=1e-3)
    assert diff_map["reason"] == pytest.approx(0.4, abs=1e-3)

    # Mark persistence round-trip
    store.add_mark("reason", "工具回灌后推理更收敛", thread_id="t1")
    assert marks_file.is_file()
    reloaded = CognitivePulseStore(marks_path=marks_file)
    assert len(reloaded.get_state(thread_id="t1")["marks"]) == 1

    # Suppression clears active run totals and suppresses diff
    store.suppress("withdrawn", note="用户撤回", thread_id="t1")
    runs_after = store.get_runs(thread_id="t1")
    assert runs_after["current"]["suppressed"] is True
    assert runs_after["current"]["totals"] == {}
    assert runs_after["diff"] == []


def test_server_loopback_guard_http_sse_and_byo_mesh(tmp_path: Path):
    with pytest.raises(ValueError, match="non-loopback"):
        VisualizerServer(host="0.0.0.0", port=0)

    # Create synthetic tiny BYO .obj mesh in tmp_path (NOT inside repo)
    mesh_dir = tmp_path / "meshes"
    mesh_dir.mkdir()
    tiny_obj = "v 0 0 0\nv 10 0 0\nv 0 10 0\nf 1 2 3\n"
    (mesh_dir / "lh.pial.obj").write_text(tiny_obj, encoding="utf-8")

    store = CognitivePulseStore()
    srv = VisualizerServer(host="127.0.0.1", port=0, store=store, mesh_dir=mesh_dir)
    base = srv.start().rstrip("/")
    try:
        # Static UI and vendor three.js served cleanly
        with urllib.request.urlopen(f"{base}/", timeout=5) as r:
            html = r.read().decode("utf-8")
            assert r.status == 200
            assert "Cognitive Pulse" in html

        with urllib.request.urlopen(f"{base}/vendor/three/build/three.module.js", timeout=5) as r:
            assert r.status == 200
            assert len(r.read()) > 100_000

        # Health & BYO mesh manifest
        st, health = _http_json(f"{base}/api/mine/health")
        assert st == 200 and health["ok"] is True
        assert health["shell"]["mode"] == "byo_obj"
        assert health["shell"]["files"][0]["name"] == "lh.pial.obj"

        # Path traversal blocked
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base}/api/mesh/..%2F..%2Fmanifest.json", timeout=5)
        assert exc_info.value.code == 404

        # Live SSE reception
        received = []

        def _sse_reader():
            with urllib.request.urlopen(f"{base}/api/mine/stream", timeout=5) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8").strip()
                    if line.startswith("data: "):
                        received.append(json.loads(line[6:]))
                        if len(received) >= 3:
                            break

        reader_thread = threading.Thread(target=_sse_reader, daemon=True)
        reader_thread.start()
        time.sleep(0.15)

        st, _ = _http_json(f"{base}/api/mine/ask", {"text": "SSE 联调测试"})
        assert st == 200
        st, _ = _http_json(f"{base}/api/mine/event", {"node": "reason", "intensity": 0.91, "note": "推演中"})
        assert st == 200
        st, _ = _http_json(f"{base}/api/mine/suppress", {"reason": "safety_pause", "note": "清灯校验"})
        assert st == 200

        reader_thread.join(timeout=3.0)
        types = [evt["type"] for evt in received]
        assert types == ["question", "event", "suppress"]
    finally:
        srv.stop()


def test_agent_rail_lifecycle_and_safety_suppression():
    store = CognitivePulseStore()
    rail = CognitivePulseVisualizerRail(store=store)
    session = SimpleNamespace(session_id="sess-42")

    async def _run():
        await rail.before_invoke(SimpleNamespace(session=session, inputs={"query": "帮我检查日志"}, extra={}))
        await rail.before_model_call(
            SimpleNamespace(session=session, inputs={"messages": [{"role": "user"}, {"role": "assistant"}, {"role": "user"}]}, extra={})
        )
        await rail.before_tool_call(SimpleNamespace(session=session, inputs={"tool_name": "grep_logs"}, extra={}))
        await rail.after_tool_call(SimpleNamespace(session=session, inputs={"tool_name": "grep_logs"}, extra={}))
        await rail.after_model_call(SimpleNamespace(session=session, inputs={}, extra={}))
        await rail.after_invoke(SimpleNamespace(session=session, inputs={}, extra={}))

        state = store.get_state(thread_id="sess-42")
        nodes = [e["node"] for e in state["recent"] if e["type"] == "event"]
        assert nodes == ["perception", "memory", "reason", "tools", "reason", "reflect", "language", "output"]

        # Trigger safety pause on next turn
        await rail.before_invoke(
            SimpleNamespace(session=session, inputs={"query": "sensitive"}, extra={"safety_pause": True})
        )
        state2 = store.get_state(thread_id="sess-42")
        assert state2["recent"][-1]["type"] == "suppress"
        assert state2["recent"][-1]["suppressionReason"] == "safety_pause"

    asyncio.run(_run())


def test_openjiuwen_tools_invoke_and_stream():
    store = CognitivePulseStore()
    emit_tool = EmitCognitivePulseTool(store=store)
    compare_tool = CompareCognitiveRunsTool(store=store)
    srv_tool = VisualizerServerTool(store=store)

    async def _run():
        store.start_run("T1")
        r1 = await emit_tool.invoke({"node": "perception", "intensity": 0.7})
        assert r1.success is True
        assert r1.data["event"]["node"] == "perception"

        store.start_run("T2")
        r2 = await emit_tool.invoke({"node": "reason", "intensity": 0.95, "note": "deep plan"})
        assert r2.success is True

        bad = await emit_tool.invoke({"node": "nonexistent_region"})
        assert bad.success is False

        cmp_chunks = [c async for c in compare_tool.stream({})]
        assert len(cmp_chunks) == 1
        assert cmp_chunks[0].success is True
        assert cmp_chunks[0].data["run_count"] == 2
        assert any(d["node"] == "reason" and d["direction"] == "up" for d in cmp_chunks[0].data["diff"])

        srv_res = await srv_tool.invoke({"port": 0})
        assert srv_res.success is True
        assert srv_res.data["running"] is True
        assert srv_res.data["shell"]["mode"] == "procedural"
        from cognitive_pulse_viz.server import get_default_server

        srv = get_default_server()
        assert srv is not None
        srv.stop()

    asyncio.run(_run())
