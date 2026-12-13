/**
 * bridge.js — Canonical SSE + polling fallback event stream client.
 * Handles question, event, mark, and safety suppression events with deduplication by eventId.
 */

export class EventBridge {
    constructor(onEvent, onState = () => {}, { threadId = '' } = {}) {
        Object.assign(this, {
            onEvent,
            onState,
            threadId,
            es: null,
            poller: null,
            retry: null,
            cursor: '',
            seen: new Set(),
            connected: false,
            closed: false,
            polling: false,
        });
    }

    url(route) {
        const qs = new URLSearchParams();
        if (this.threadId) qs.set('threadId', this.threadId);
        if (this.cursor) qs.set('after', this.cursor);
        return `/api/mine/${route}?${qs.toString()}`;
    }

    consume(data) {
        if (!data || (this.threadId && data.threadId !== this.threadId)) return;
        if (!data.eventId || this.seen.has(data.eventId)) return;
        if (!['question', 'event', 'mark', 'suppress'].includes(data.type)) return;
        this.seen.add(data.eventId);
        if (this.seen.size > 2000) this.seen.delete(this.seen.values().next().value);
        this.cursor = data.eventId;
        this.onEvent(data);
    }

    connect() {
        this.closed = false;
        this.openSSE();
    }

    openSSE() {
        if (this.closed || this.es) return;
        this.onState('connecting');
        try {
            const es = (this.es = new EventSource(this.url('stream')));
            es.onopen = () => {
                if (this.closed) return;
                this.connected = true;
                this.stopPolling();
                this.onState('connected');
            };
            es.onmessage = (msg) => {
                try {
                    this.consume(JSON.parse(msg.data));
                } catch {
                    this.onState('event-error');
                }
            };
            es.addEventListener('gap', () => this.onState('gap'));
            es.onerror = () => {
                if (this.closed) return;
                this.connected = false;
                this.onState('disconnected');
                es.close();
                this.es = null;
                this.startPolling();
                clearTimeout(this.retry);
                this.retry = setTimeout(() => this.openSSE(), 3500);
            };
        } catch {
            this.es = null;
            this.onState('polling');
            this.startPolling();
        }
    }

    async poll() {
        if (this.closed || this.polling) return;
        this.polling = true;
        try {
            const r = await fetch(this.url('state'));
            if (!r.ok) throw new Error('state unavailable');
            const s = await r.json();
            if (this.closed) return;
            for (const evt of s.recent || []) this.consume(evt);
            this.onState(s.gap ? 'gap' : 'polling');
        } catch {
            if (!this.closed) this.onState('disconnected');
        } finally {
            this.polling = false;
        }
    }

    startPolling() {
        if (this.poller || this.closed) return;
        this.poll();
        this.poller = setInterval(() => this.poll(), 1500);
    }

    stopPolling() {
        clearInterval(this.poller);
        this.poller = null;
    }

    disconnect() {
        this.closed = true;
        this.connected = false;
        this.es?.close();
        this.es = null;
        this.stopPolling();
        clearTimeout(this.retry);
        this.retry = null;
    }
}
