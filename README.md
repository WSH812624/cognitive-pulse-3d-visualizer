# Cognitive Pulse 3D Visualizer (`cognitive-pulse-3d-visualizer`)

> **Pure-MIT 3D Agent Cognitive Pulse Visualizer Plugin for openJiuwen**  
> 100% MIT 合规 · 零第三方外部网格夹带 · 离线 Three.js + SSE · 原生 `AgentRail` + 3 个 `Tool`

---

## 核心价值

把原本停留在终端日志里的智能体运行过程，变成一块**可实时点亮、可回放、可对比、带安全抑制护栏**的 3D 认知脉冲看板：

- **原生 `AgentRail`（`CognitivePulseVisualizerRail`）**：挂载到任意 openJiuwen Agent（含多智能体专家团）后，按生命周期自动点亮：
  - `before_invoke` → `perception`（感知）
  - `before_model_call` → `memory`（记忆回放）+ `reason`（推理）
  - `before_tool_call` / `after_tool_call` → `tools`（工具）→ `reason`（结果回灌）
  - `after_model_call` → `reflect`（元认知复盘）
  - `after_invoke` → `language`（语言组织）+ `output`（输出交付）
- **3 个开箱即用的 openJiuwen `Tool`**：
  - `emit_cognitive_pulse`：推送节点脉冲或安全抑制事件（自动脱敏 `sk-` / `ghp_` / `Bearer` 密钥）
  - `compare_cognitive_runs`：计算当前运行与上一次运行各节点累计脉冲差值（`▲ / ▼`）
  - `start_cognitive_visualizer`：拉起纯 Python 标准库零依赖的 `127.0.0.1` HTTP + SSE 本地可视化服务
- **安全抑制与防误导硬约束**：
  - 当会话触发 `refused` / `withdrawn` / `overturned` / `safety_pause` / `crisis_pause` / `consent_revoked` 时，立即发出 `suppress` 事件清空当前 3D 高亮，绝不继续渲染未确认或高危叙事；
  - 界面顶部常驻 **「智能体认知状态概念示意 · 非真实脑电/脑成像测量或临床诊断」** 声明。
- **100% 纯 MIT 开源合规边界**：
  - 基于 MIT 协议的 `digin1/brain-threejs`（NeuroSphere）改造 + 本地离线 `three.js r160`（MIT），在 `LICENSE` 与 `THIRD_PARTY_NOTICES.md` 完整保留上游 MIT 版权声明；
  - **默认使用纯 JS 程序化生成的双半球神经网络外壳**（加载 <30ms、打包体积仅 ~500 KB、**绝不夹带任何 CC BY-SA 3.0 外部人脑网格文件**）；
  - 同时保留可选的 **BYO OBJ 槽位**（命令行 `--mesh-dir` 或浏览器右上角「载入本地 OBJ」），方便用户在本地按各自网格协议加载高精度 `.obj` 模型。

---

## 快速开始

### 1. 独立启动本地 3D 可视化服务（零第三方依赖）

```bash
python -m cognitive_pulse_viz.cli --port 8134 --demo
# 访问 http://127.0.0.1:8134/
```

如需加载本地自备的 `.obj` 网格：

```bash
python -m cognitive_pulse_viz.cli --port 8134 --mesh-dir /path/to/your/obj_dir
```

### 2. 挂载到 openJiuwen Agent

```python
from cognitive_pulse_viz import (
    CognitivePulseVisualizerRail,
    EmitCognitivePulseTool,
    CompareCognitiveRunsTool,
    VisualizerServerTool,
    start_visualizer_server,
)

srv = start_visualizer_server(port=8134)
rail = CognitivePulseVisualizerRail()
# 将 rail 注册到你的 openJiuwen DeepAgent / Expert 生命周期中
print("3D Visualizer:", srv.url)
```

### 3. 通过 HTTP API 推送事件

```bash
# 新建一次历程
curl -X POST http://127.0.0.1:8134/api/mine/ask \
  -H "Content-Type: application/json" \
  -d '{"text":"分析这段日志为什么超时"}'

# 推送单条脉冲
curl -X POST http://127.0.0.1:8134/api/mine/event \
  -H "Content-Type: application/json" \
  -d '{"node":"reason","intensity":0.95,"note":"定位到阻塞 I/O 路径"}'

# 触发安全抑制（立即熄灭高亮）
curl -X POST http://127.0.0.1:8134/api/mine/suppress \
  -H "Content-Type: application/json" \
  -d '{"reason":"safety_pause","note":"用户撤回授权，清空示意高亮"}'
```

---

## 目录结构

```text
cognitive-pulse-3d-visualizer/
├── manifest.json               # openJiuwen plugin 清单（1 Rail + 3 Tools）
├── rail.py                     # AgentRail 顶层入口
├── tools.py                    # Tool 顶层入口
├── LICENSE                     # MIT 协议（含上游 digin1/brain-threejs 声明）
├── THIRD_PARTY_NOTICES.md      # 第三方开源组件与可选 OBJ 合规边界说明
├── cognitive_pulse_viz/
│   ├── protocol.py             # 节点规范、密钥脱敏、安全抑制策略、历程差值计算
│   ├── store.py                # 线程安全事件环、SSE 广播、历程对比、marks.jsonl
│   ├── server.py               # 零依赖 127.0.0.1 HTTP + SSE 服务 + 可选 BYO OBJ
│   ├── rail.py                 # CognitivePulseVisualizerRail
│   ├── tools.py                # Emit / Compare / StartServer 三个 Tool
│   ├── cli.py                  # 命令行入口
│   └── web/                    # 离线 Three.js r160 + 程序化双半球壳 + 玻璃拟态 HUD
└── tests/
    └── test_cognitive_pulse_viz.py
```

---

## 开源许可

本插件代码及内置全部资源均采用 **MIT License**。详见 [LICENSE](./LICENSE) 与 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)。
