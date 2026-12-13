/**
 * main.js — Orchestrates Scene3D, ActivityEngine, NetworkView, EventBridge,
 * journey replay, run-vs-run diffing, node marks, safety suppression, and BYO OBJ loading.
 */

import * as THREE from 'three';
import { ActivityEngine } from './engine.js';
import { Scene3D } from './scene3d.js';
import { NetworkView } from './network.js';
import { EventBridge } from './bridge.js';

const $ = (id) => document.getElementById(id);

const DEMO_STEPS = [
    ['perception', 0.92, '接收提问与上下文线索', 0],
    ['memory', 0.80, '检索相关记忆与约束', 320],
    ['reason', 0.98, '规划推理路径与验证条件', 680],
    ['tools', 0.90, '调用外部工具获取事实', 1050],
    ['reflect', 0.85, '护栏复盘与边界核对', 1420],
    ['output', 0.95, '生成最终回复并交付', 1780],
];

async function boot() {
    const statusLine = $('status-line');
    const shellBadge = $('shell-badge');
    const bridgeBadge = $('bridge-badge');
    const disclaimerBanner = $('disclaimer-banner');
    const journeyList = $('journey-list');
    const journeyEmpty = $('journey-empty');
    const journeyQuestion = $('journey-question');
    const journeyMeta = $('journey-meta');
    const suppressionAlert = $('suppression-alert');
    const diffChips = $('diff-chips');
    const markList = $('mark-list');
    const btnReplay = $('btn-replay');

    const cfg = await fetch('/config/nervous-system.json').then((r) => r.json());
    if (cfg.meta?.disclaimer) disclaimerBanner.textContent = cfg.meta.disclaimer;

    const scene3d = new Scene3D($('viewport'));
    const shellInfo = await scene3d.loadShell((_p, txt) => {
        statusLine.textContent = txt;
    });
    updateShellBadge(shellInfo.mode);

    const engine = new ActivityEngine(cfg, cfg.simulation);
    const net = new NetworkView(scene3d.scene, cfg, shellInfo.matrix);
    const nodeMeta = new Map(cfg.nodes.map((n) => [n.id, n]));
    const markedNodes = new Set();
    let currentJourney = [];
    let journeyStartTs = 0;
    let replayTimers = [];
    let presetTimers = [];

    function updateShellBadge(mode) {
        shellBadge.textContent = mode === 'byo_obj' ? '本地 OBJ 网格' : 'MIT 程序化双半球壳';
        $('btn-procedural').hidden = mode !== 'byo_obj';
    }

    function clearTimers(arr) {
        while (arr.length) clearTimeout(arr.pop());
    }

    // ---- Build node list ----
    const barFills = new Map();
    const nodeRows = new Map();
    const nodeListEl = $('node-list');
    cfg.nodes.forEach((n, idx) => {
        const li = document.createElement('li');
        li.className = 'node-item';
        li.title = `${n.label} (${n.en}) · ${n.desc} [快捷键 ${idx + 1}]`;
        li.innerHTML = `
            <span class="dot" style="background:${n.color};box-shadow:0 0 8px ${n.color};"></span>
            <span class="node-name">${n.label}</span>
            <span class="bar-wrap"><span class="bar-fill" style="background:${n.color};"></span></span>
            <button class="mark-btn" type="button" title="添加节点标记">✎</button>
        `;
        li.addEventListener('mouseenter', () => net.setNodeHover(n.id, true));
        li.addEventListener('mouseleave', () => net.setNodeHover(n.id, false));
        li.addEventListener('click', (ev) => {
            if (ev.target.closest('.mark-btn')) return;
            fireLocalNode(n.id, 0.92, `手动点击节点：${n.label}`);
        });
        li.querySelector('.mark-btn').addEventListener('click', (ev) => {
            ev.stopPropagation();
            openMarkDialog(n.id);
        });
        nodeListEl.appendChild(li);
        barFills.set(n.id, li.querySelector('.bar-fill'));
        nodeRows.set(n.id, li);
    });

    // ---- Build circuit presets ----
    const presetListEl = $('preset-list');
    for (const key of Object.keys(cfg.presets || {})) {
        const preset = cfg.presets[key];
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn';
        btn.textContent = preset.label;
        btn.title = preset.desc || '';
        btn.addEventListener('click', () => runPreset(preset));
        presetListEl.appendChild(btn);
    }

    function runPreset(preset) {
        clearTimers(presetTimers);
        suppressionAlert.hidden = true;
        statusLine.textContent = `播放回路预设：${preset.label}`;
        for (const [nodeId, intensity, delay] of preset.steps) {
            presetTimers.push(
                setTimeout(() => {
                    engine.activate(nodeId, intensity);
                }, delay)
            );
        }
    }

    async function fireLocalNode(nodeId, intensity, note) {
        suppressionAlert.hidden = true;
        engine.activate(nodeId, intensity);
        try {
            await fetch('/api/mine/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ node: nodeId, intensity, note, source: 'ui' }),
            });
        } catch {
            // Local click already activated engine
        }
    }

    function renderJourney() {
        journeyList.innerHTML = '';
        journeyEmpty.hidden = currentJourney.length > 0;
        btnReplay.disabled = currentJourney.length === 0;
        journeyMeta.textContent = currentJourney.length ? `${currentJourney.length} 条脉冲` : '等待脉冲…';

        for (const evt of currentJourney) {
            const meta = nodeMeta.get(evt.node);
            const li = document.createElement('li');
            li.className = 'journey-row';
            const offsetMs = Math.max(0, (evt.ts || 0) - journeyStartTs);
            const pct = Math.round((evt.intensity || 0) * 100);
            li.innerHTML = `
                <div class="journey-row-top">
                    <strong style="color:${meta?.color || '#38bdf8'}">${meta?.label || evt.node}</strong>
                    <span class="meta-text">+${offsetMs}ms · ${pct}%</span>
                </div>
                <div class="journey-note">${escapeHtml(evt.note || evt.source || '')}</div>
            `;
            li.addEventListener('click', () => {
                suppressionAlert.hidden = true;
                engine.activate(evt.node, evt.intensity || 0.9);
            });
            journeyList.appendChild(li);
        }
        journeyList.scrollTop = journeyList.scrollHeight;
    }

    async function refreshRunsDiff() {
        try {
            const r = await fetch('/api/mine/runs');
            if (!r.ok) return;
            const data = await r.json();
            if (!data.diff || !data.diff.length) {
                diffChips.innerHTML = '<span class="empty-hint">跑完两次历程后自动显示节点差异</span>';
                return;
            }
            diffChips.innerHTML = '';
            for (const item of data.diff) {
                const span = document.createElement('span');
                span.className = `chip ${item.direction}`;
                const arrow = item.direction === 'up' ? '▲' : '▼';
                span.textContent = `${item.label} ${arrow}${Math.abs(item.delta).toFixed(2)}`;
                diffChips.appendChild(span);
            }
        } catch {
            // ignore transient errors
        }
    }

    function renderMarks(marks) {
        if (!marks || !marks.length) return;
        markList.innerHTML = '';
        for (const m of marks.slice(-12).reverse()) {
            markedNodes.add(m.node);
            nodeRows.get(m.node)?.classList.add('marked');
            const li = document.createElement('li');
            li.className = 'mark-row';
            const label = nodeMeta.get(m.node)?.label || m.node;
            li.innerHTML = `<strong>${escapeHtml(label)}</strong> · ${escapeHtml(m.text)}`;
            markList.appendChild(li);
        }
    }

    // ---- SSE Event Bridge ----
    const bridge = new EventBridge(
        (evt) => {
            if (evt.type === 'question') {
                clearTimers(replayTimers);
                suppressionAlert.hidden = true;
                engine.reset();
                net.clearPulses();
                currentJourney = [];
                journeyStartTs = evt.ts || Date.now();
                journeyQuestion.hidden = false;
                journeyQuestion.textContent = `当前历程：${evt.text || '（无标题）'}`;
                renderJourney();
                refreshRunsDiff();
                return;
            }
            if (evt.type === 'suppress') {
                clearTimers(replayTimers);
                clearTimers(presetTimers);
                engine.reset();
                net.clearPulses();
                currentJourney = [];
                renderJourney();
                suppressionAlert.hidden = false;
                suppressionAlert.textContent = `已触发安全抑制（${evt.suppressionReason}）：已自动熄灭全部节点高亮。${evt.note ? ' ' + evt.note : ''}`;
                statusLine.textContent = `安全抑制生效：${evt.suppressionReason}`;
                refreshRunsDiff();
                return;
            }
            if (evt.type === 'mark') {
                markedNodes.add(evt.node);
                nodeRows.get(evt.node)?.classList.add('marked');
                fetch('/api/mine/state')
                    .then((r) => r.json())
                    .then((s) => renderMarks(s.marks || []))
                    .catch(() => {});
                return;
            }
            if (evt.type === 'event') {
                suppressionAlert.hidden = true;
                if (!journeyStartTs) journeyStartTs = evt.ts || Date.now();
                currentJourney.push(evt);
                engine.activate(evt.node, evt.intensity ?? 0.85);
                renderJourney();
                refreshRunsDiff();
            }
        },
        (state) => {
            const labels = {
                connected: 'SSE 已连接',
                connecting: 'SSE 连接中…',
                polling: '轮询同步中',
                disconnected: 'SSE 断开重试中',
                gap: '已补齐历史事件',
            };
            bridgeBadge.textContent = labels[state] || state;
            bridgeBadge.className = `badge badge-sse ${state === 'connected' ? 'connected' : state === 'disconnected' ? 'disconnected' : ''}`;
        }
    );
    bridge.connect();

    // Load initial marks & diff
    fetch('/api/mine/state')
        .then((r) => r.json())
        .then((s) => {
            if (Array.isArray(s.marks) && s.marks.length) renderMarks(s.marks);
        })
        .catch(() => {});
    refreshRunsDiff();

    // ---- Ask / Demo / Suppress / Replay / Clear ----
    $('btn-ask').addEventListener('click', async () => {
        const text = $('ask-input').value.trim() || '新认知历程';
        await fetch('/api/mine/ask', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text, source: 'ui' }),
        });
        $('ask-input').value = '';
    });

    $('btn-demo').addEventListener('click', async () => {
        const text = $('ask-input').value.trim() || '6 步演示：智能体认知脉冲全链路';
        await fetch('/api/mine/ask', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text, source: 'demo' }),
        });
        clearTimers(presetTimers);
        for (const [node, intensity, note, delay] of DEMO_STEPS) {
            presetTimers.push(
                setTimeout(() => {
                    fetch('/api/mine/event', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ node, intensity, note, source: 'demo' }),
                    }).catch(() => {});
                }, delay)
            );
        }
    });

    $('btn-suppress').addEventListener('click', async () => {
        await fetch('/api/mine/suppress', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reason: 'safety_pause', note: '演示安全暂停或用户撤回时立即清灯', source: 'ui-test' }),
        });
    });

    btnReplay.addEventListener('click', () => {
        if (!currentJourney.length) return;
        clearTimers(replayTimers);
        suppressionAlert.hidden = true;
        engine.reset();
        net.clearPulses();
        const t0 = currentJourney[0].ts || 0;
        const rawSpan = Math.max(1, (currentJourney[currentJourney.length - 1].ts || t0) - t0);
        const scale = rawSpan > 3400 ? 3400 / rawSpan : 1;
        currentJourney.forEach((evt, idx) => {
            const wait = Math.round(((evt.ts || t0) - t0) * scale) + idx * 60;
            replayTimers.push(
                setTimeout(() => {
                    engine.activate(evt.node, evt.intensity || 0.85);
                }, wait)
            );
        });
    });

    $('btn-clear').addEventListener('click', () => {
        clearTimers(replayTimers);
        clearTimers(presetTimers);
        engine.reset();
        net.clearPulses();
    });

    // ---- Sliders & Toggles ----
    $('s-decay').addEventListener('input', (e) => {
        const v = Number(e.target.value);
        $('v-decay').textContent = v.toFixed(3);
        engine.setDecay(v);
    });
    $('s-spread').addEventListener('input', (e) => {
        const v = Number(e.target.value);
        $('v-spread').textContent = v.toFixed(3);
        engine.setSpread(v);
        net.glowSpread = v;
    });
    $('s-speed').addEventListener('input', (e) => {
        const v = Number(e.target.value);
        $('v-speed').textContent = `${v.toFixed(1)}×`;
        engine.setSpeed(v);
    });
    $('s-bloom').addEventListener('input', (e) => {
        const v = Number(e.target.value);
        $('v-bloom').textContent = v.toFixed(2);
        scene3d.setBloom(v);
    });

    document.querySelectorAll('.tgl').forEach((btn) => {
        btn.addEventListener('click', () => {
            btn.classList.toggle('active');
            const on = btn.classList.contains('active');
            const mode = btn.dataset.toggle;
            if (mode === 'shell') scene3d.setShellVisible(on);
            if (mode === 'edges') net.setEdgesVisible(on);
            if (mode === 'labels') net.setLabelsVisible(on);
            if (mode === 'rotate') scene3d.setAutoRotate(on);
        });
    });

    $('btn-reset-view').addEventListener('click', () => scene3d.resetView());

    // ---- BYO Local OBJ Upload & Fallback ----
    $('obj-upload').addEventListener('change', async (e) => {
        try {
            const info = await scene3d.loadCustomObjFiles(e.target.files, (_p, txt) => {
                statusLine.textContent = txt;
            });
            net.rebuildMatrix(info.matrix);
            updateShellBadge(info.mode);
        } catch (err) {
            statusLine.textContent = `加载 OBJ 失败：${err.message}`;
        }
    });

    $('btn-procedural').addEventListener('click', () => {
        const info = scene3d.loadProceduralShell((_p, txt) => {
            statusLine.textContent = txt;
        });
        net.rebuildMatrix(info.matrix);
        updateShellBadge(info.mode);
    });

    // ---- Node Mark Dialog ----
    const markDialog = $('mark-dialog');
    let markTargetNode = '';
    function openMarkDialog(nodeId) {
        markTargetNode = nodeId;
        $('mark-node-title').textContent = nodeMeta.get(nodeId)?.label || nodeId;
        $('mark-text').value = '';
        markDialog.showModal();
    }
    $('mark-cancel').addEventListener('click', () => markDialog.close());
    $('mark-form').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const text = $('mark-text').value.trim();
        if (!text || !markTargetNode) return;
        await fetch('/api/mine/mark', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node: markTargetNode, text }),
        });
        markDialog.close();
    });

    // ---- 3D Picking & Keyboard 1-8 ----
    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let hovered = null;
    scene3d.renderer.domElement.addEventListener('pointermove', (ev) => {
        const rect = scene3d.renderer.domElement.getBoundingClientRect();
        pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(pointer, scene3d.camera);
        const hit = net.raycast(raycaster);
        if (hit !== hovered) {
            if (hovered) net.setNodeHover(hovered, false);
            if (hit) net.setNodeHover(hit, true);
            hovered = hit;
            scene3d.renderer.domElement.style.cursor = hit ? 'pointer' : '';
        }
    });
    scene3d.renderer.domElement.addEventListener('click', () => {
        if (hovered) {
            const label = nodeMeta.get(hovered)?.label || hovered;
            fireLocalNode(hovered, 0.92, `3D 视图点击：${label}`);
        }
    });
    window.addEventListener('keydown', (ev) => {
        if (ev.target && ['INPUT', 'TEXTAREA'].includes(ev.target.tagName)) return;
        const idx = Number(ev.key) - 1;
        if (idx >= 0 && idx < cfg.nodes.length) {
            const n = cfg.nodes[idx];
            fireLocalNode(n.id, 0.92, `快捷键 ${ev.key} 触发：${n.label}`);
        }
    });

    // Expose deterministic inspection hook for automated probes
    window.__COGNITIVE_PULSE_VIZ__ = {
        getState: () => ({
            ready: true,
            shellMode: scene3d.shellMode,
            nodeCount: cfg.nodes.length,
            journeyCount: currentJourney.length,
            engine: engine.snapshot(),
            suppressed: !suppressionAlert.hidden,
        }),
    };

    // ---- Main render loop ----
    let last = performance.now();
    function tick(now) {
        requestAnimationFrame(tick);
        const dt = Math.min(0.05, (now - last) / 1000);
        last = now;
        const pulses = engine.update(dt);
        for (const p of pulses) {
            if (Math.random() < 0.35) net.spawnPulse(p.from, p.to, p.amount, 0.42);
        }
        net.applyActivity(engine);
        net.update(dt);
        for (const [id, fill] of barFills) {
            fill.style.width = `${Math.round(engine.get(id) * 100)}%`;
        }
        scene3d.render();
    }
    requestAnimationFrame(tick);
}

function escapeHtml(str) {
    return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

boot().catch((err) => {
    const el = document.getElementById('status-line');
    if (el) el.textContent = `初始化失败：${err.message}`;
    console.error(err);
});
