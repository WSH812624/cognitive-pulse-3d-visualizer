/**
 * engine.js — Pure-logic cognitive activity propagation engine (MIT).
 * Derived from digin1/brain-threejs (MIT) and refactored for config-driven agent nodes.
 */

export class ActivityEngine {
    constructor(cfg, sim = {}) {
        this.decay = sim.decay ?? 0.965;
        this.spread = sim.spread ?? 0.055;
        this.threshold = sim.threshold ?? 0.02;
        this.timeScale = 1;

        this.ids = cfg.nodes.map((n) => n.id);
        this.activity = new Map(this.ids.map((id) => [id, 0]));
        this.adj = new Map(this.ids.map((id) => [id, []]));
        this.edges = [];

        for (const e of cfg.edges) {
            if (!this.adj.has(e.from) || !this.activity.has(e.to)) continue;
            this.adj.get(e.from).push({ to: e.to, weight: e.weight });
            this.edges.push({ from: e.from, to: e.to, weight: e.weight });
        }

        this.frameCount = 0;
        this.peak = new Map(this.ids.map((id) => [id, 0]));
    }

    activate(id, intensity = 1.0) {
        if (!this.activity.has(id)) return false;
        const cur = this.activity.get(id);
        const next = Math.min(1.0, cur + Math.max(0, Math.min(1, Number(intensity) || 0)));
        this.activity.set(id, next);
        if (next > (this.peak.get(id) || 0)) this.peak.set(id, next);
        return true;
    }

    get(id) {
        return this.activity.get(id) || 0;
    }

    total() {
        let sum = 0;
        for (const v of this.activity.values()) sum += v;
        return sum;
    }

    update(dt) {
        const scaled = dt * this.timeScale;
        if (scaled <= 0) return [];
        const f = Math.min(scaled * 60, 4);
        const decayF = Math.pow(this.decay, f);

        for (const [id, v] of this.activity) {
            let a = v * decayF;
            if (a < this.threshold) a = 0;
            this.activity.set(id, a);
        }

        const pending = new Map();
        const pulses = [];
        for (const [from, targets] of this.adj) {
            const src = this.activity.get(from);
            if (src <= 0.001) continue;
            for (const { to, weight } of targets) {
                const amount = src * weight * this.spread * f;
                if (amount <= 0) continue;
                pending.set(to, (pending.get(to) || 0) + amount);
                if (amount > 0.0045) pulses.push({ from, to, amount });
            }
        }

        for (const [id, add] of pending) {
            const v = Math.min(1.0, this.activity.get(id) + add);
            this.activity.set(id, v);
            if (v > (this.peak.get(id) || 0)) this.peak.set(id, v);
        }

        this.frameCount++;
        return pulses;
    }

    reset() {
        for (const id of this.ids) this.activity.set(id, 0);
    }

    setSpeed(x) { this.timeScale = Math.max(0.05, Math.min(5, x)); }
    setDecay(d) { this.decay = Math.max(0.5, Math.min(0.9999, d)); }
    setSpread(s) { this.spread = Math.max(0, Math.min(0.5, s)); }

    snapshot() {
        return {
            frames: this.frameCount,
            total: Number(this.total().toFixed(3)),
            active: [...this.activity.entries()]
                .filter(([, v]) => v >= 0.05)
                .map(([id, v]) => ({ id, v: Number(v.toFixed(3)) }))
                .sort((a, b) => b.v - a.v),
        };
    }
}
