"""Command-line launcher for Cognitive Pulse 3D Visualizer."""

import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

from cognitive_pulse_viz.server import VisualizerServer
from cognitive_pulse_viz.store import CognitivePulseStore

DEMO_SEQUENCE = [
    ("perception", 0.92, "接收问题：解释智能体如何完成多步骤推理与反思"),
    ("memory", 0.80, "检索历史对话记忆与领域规范"),
    ("reason", 0.98, "分解子目标并规划工具调用序列"),
    ("tools", 0.90, "调用外部检索与结构化校验工具"),
    ("reflect", 0.84, "核对证据边界与安全约束，复盘推理链"),
    ("language", 0.78, "组织清晰、无夸大的表达"),
    ("output", 0.94, "输出最终答复"),
]


def _run_demo_loop(store: CognitivePulseStore) -> None:
    time.sleep(1.2)
    store.start_run("示例：展示智能体完整认知脉冲回路", source="demo")
    for node, intensity, note in DEMO_SEQUENCE:
        store.emit_pulse({"node": node, "intensity": intensity, "note": note}, default_source="demo")
        time.sleep(0.55)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="cognitive-pulse-viz",
        description="Pure-MIT 3D Agent Cognitive Pulse Visualizer (loopback HTTP + SSE + Offline Three.js)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (loopback only by default)")
    parser.add_argument("--port", type=int, default=8134, help="HTTP + SSE port (default: 8134)")
    parser.add_argument("--mesh-dir", type=Path, default=None, help="Optional user-supplied local OBJ mesh folder")
    parser.add_argument("--marks-file", type=Path, default=None, help="Optional JSONL path to persist node marks")
    parser.add_argument("--open", action="store_true", help="Open visualizer URL in default browser")
    parser.add_argument("--demo", action="store_true", help="Emit a sample agent cognitive trace after startup")
    args = parser.parse_args(argv)

    store = CognitivePulseStore(marks_path=args.marks_file)
    srv = VisualizerServer(host=args.host, port=args.port, store=store, mesh_dir=args.mesh_dir)
    url = srv.start()
    print(f"[cognitive-pulse-viz] Listening at {url}")
    print(f"[cognitive-pulse-viz] Shell mode: {srv._mesh_manifest()['mode']}")
    print("[cognitive-pulse-viz] Press Ctrl+C to stop.")

    if args.open:
        webbrowser.open(url)
    if args.demo:
        threading.Thread(target=_run_demo_loop, args=(store,), daemon=True).start()

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        srv.stop()
        return 0


if __name__ == "__main__":
    sys.exit(main())
