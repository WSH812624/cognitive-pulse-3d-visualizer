---
name: cognitive-pulse-3d-visualizer
description: Pure-MIT 3D Agent Cognitive Pulse Visualizer plugin for openJiuwen — hooks an AgentRail and 3 Tools to stream real-time cognitive telemetry pulses over local loopback HTTP/SSE into an offline Three.js procedural dual-hemisphere viewer with replay, run-vs-run diff, node marks, and suppression-safe lighting guards.
---

# Cognitive Pulse 3D Visualizer

Use this plugin when you want live 3D visual observability for an openJiuwen Agent or Expert Team without external cloud services, without external CDN dependencies, and with strict MIT license hygiene.

## Capabilities

1. **`CognitivePulseVisualizerRail` (`rail.py`)**: Automatically emits non-blocking cognitive pulses (`perception`, `memory`, `reason`, `tools`, `reflect`, `language`, `output`) across agent lifecycle hooks and immediately suppresses/clears lighting whenever `safety_pause`, `refused`, `withdrawn`, `overturned`, `crisis_pause`, or `consent_revoked` is set.
2. **Tools (`tools.py`)**:
   - `emit_cognitive_pulse` — emit manual pulse or suppression events (with automatic secret redaction).
   - `compare_cognitive_runs` — compare node totals between current and previous runs.
   - `start_cognitive_visualizer` — start or inspect the `127.0.0.1` loopback HTTP + SSE + offline Three.js server.
3. **Pure-MIT 3D Viewer**: Ships with a procedural dual-hemisphere neural shell (<30 ms load, zero CC BY-SA meshes) plus an optional local BYO `.obj` loader (`--mesh-dir` or browser file picker).

## Safety & Non-Medical Boundary

- Always preserve the non-medical conceptual disclaimer (`智能体认知状态概念示意 · 非真实脑电/脑成像测量或临床诊断`).
- Never suppress or bypass safety-suppression clear events (`suppress`).
- Bind strictly to loopback (`127.0.0.1`) by default and redact API keys before broadcast.
