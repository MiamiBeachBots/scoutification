// Scouting form: renders CONFIG (config.js) and submits straight to the server.
// Pit tab  -> POST /api/pit    Match tab -> POST /api/match
// Drafts are kept per tab in localStorage (photos excluded), so a failed submit
// on bad event Wi-Fi never loses answers: fix the connection and press Submit again.

'use strict';

const ENDPOINTS = { tab_pre_scouting: '/api/pit', tab_match_scouting: '/api/match' };
const KEEP_AFTER_SUBMIT = {               // fields that stay filled for the next entry
    tab_pre_scouting: ['pre_scouter_name'],
    tab_match_scouting: ['scouter_name', 'alliance'],
};
const PHOTO_MAX_SIDE = 1024;
const PHOTO_QUALITY = 0.7;

const store = {
    get(key, fallback = null) {
        try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); }
        catch { return fallback; }
    },
    set(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* quota/private mode: drafts are best effort */ }
    },
    remove(key) { try { localStorage.removeItem(key); } catch { /* ignore */ } },
};

class ScoutingForm {
    constructor() {
        this.form = document.getElementById('scouting-form');
        this.formArea = document.getElementById('form-area');
        this.gate = document.getElementById('code-gate');
        this.codeInput = document.getElementById('scout-code');
        this.submitBtn = document.getElementById('submit-btn');
        this.status = document.getElementById('status-container');

        this.counters = {};
        this.photos = {};
        this.fieldsByTab = {};
        this.activeTab = store.get('activeTab', CONFIG.tabs[0].id);
        if (!ENDPOINTS[this.activeTab]) this.activeTab = CONFIG.tabs[0].id;

        CONFIG.fields.forEach(f => {
            const tab = CONFIG.categories[f.category].tab;
            (this.fieldsByTab[tab] ||= []).push(f);
        });

        this.render();
        document.getElementById('reset-btn').addEventListener('click', () => this.reset(false));
        this.submitBtn.addEventListener('click', () => this.submit());
        document.getElementById('code-btn').addEventListener('click', () => this.checkCode());
        this.codeInput.addEventListener('keydown', e => { if (e.key === 'Enter') this.checkCode(); });
        this.loadServerConfig();
    }

    // ── Server config + scout code ───────────────────────────────

    async loadServerConfig() {
        try {
            const res = await fetch('/api/config', { cache: 'no-store' });
            const cfg = await res.json();
            document.getElementById('event-key').textContent = cfg.event_key;
            this.showForm(!cfg.code_required || store.get('scoutCode'));
        } catch {
            document.getElementById('event-key').textContent = 'offline';
            this.showForm(true);   // let them fill in; submit will tell them if it fails
            this.showStatus('Cannot reach the server right now. You can still fill the form in.', 'error');
        }
    }

    showForm(show) {
        this.formArea.classList.toggle('hidden', !show);
        this.gate.classList.toggle('hidden', show);
        if (!show) this.codeInput.focus();
    }

    async checkCode() {
        const code = this.codeInput.value.trim();
        if (!code) return;
        try {
            const res = await fetch('/api/check-code', { method: 'POST', headers: { 'X-Scout-Code': code } });
            if (res.ok) {
                store.set('scoutCode', code);
                this.codeInput.value = '';
                this.showForm(true);
                this.showStatus('Code accepted.', 'success');
            } else {
                this.showStatus('That code is wrong. Check with your scouting lead.', 'error');
            }
        } catch {
            this.showStatus('Cannot reach the server. Check your connection.', 'error');
        }
    }

    // ── Rendering ────────────────────────────────────────────────

    render() {
        const tabBar = document.createElement('div');
        tabBar.className = 'tab-container';
        this.form.appendChild(tabBar);

        CONFIG.tabs.forEach(tab => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'tab-btn';
            btn.textContent = tab.label;
            btn.dataset.tab = tab.id;
            btn.addEventListener('click', () => this.switchTab(tab.id));
            tabBar.appendChild(btn);

            const content = document.createElement('div');
            content.className = 'tab-content';
            content.id = tab.id;
            this.form.appendChild(content);
        });

        Object.entries(CONFIG.categories).forEach(([key, cat]) => {
            const fields = CONFIG.fields.filter(f => f.category === key);
            if (!fields.length) return;
            const section = document.createElement('div');
            section.className = 'form-section';
            const h = document.createElement('h2');
            h.textContent = cat.label;
            section.appendChild(h);
            if (cat.note) {
                const p = document.createElement('p');
                p.className = 'category-note';
                p.textContent = cat.note;
                section.appendChild(p);
            }
            fields.forEach(f => section.appendChild(this.field(f, cat.tab)));
            document.getElementById(cat.tab).appendChild(section);
        });

        CONFIG.tabs.forEach(t => this.restoreDraft(t.id));
        this.switchTab(this.activeTab);
    }

    switchTab(id) {
        this.activeTab = id;
        store.set('activeTab', id);
        this.form.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === id));
        this.form.querySelectorAll('.tab-content').forEach(c => c.classList.toggle('active', c.id === id));
    }

    field(f, tab) {
        const group = document.createElement('div');
        group.className = 'form-group';
        const label = document.createElement('label');
        label.textContent = f.label + (f.required ? ' *' : '');
        label.htmlFor = f.id;
        group.appendChild(label);

        const save = () => this.saveDraft(tab);
        let el;
        switch (f.type) {
            case 'counter': {
                el = document.createElement('div');
                el.className = 'counter-control';
                const min = f.min ?? 0, max = f.max ?? 999;
                const minus = Object.assign(document.createElement('button'), { type: 'button', className: 'counter-btn minus', textContent: '−' });
                const value = Object.assign(document.createElement('div'), { className: 'counter-value', id: f.id + '-value', textContent: '0' });
                const plus = Object.assign(document.createElement('button'), { type: 'button', className: 'counter-btn plus', textContent: '+' });
                minus.setAttribute('aria-label', `${f.label}: minus one`);
                plus.setAttribute('aria-label', `${f.label}: plus one`);
                this.counters[f.id] = 0;
                const bump = d => {
                    const n = Math.min(max, Math.max(min, this.counters[f.id] + d));
                    this.counters[f.id] = n; value.textContent = n; save();
                };
                minus.addEventListener('click', () => bump(-1));
                plus.addEventListener('click', () => bump(1));
                el.append(minus, value, plus);
                break;
            }
            case 'checkbox': {
                el = document.createElement('div');
                el.className = 'checkbox-wrapper';
                const cb = Object.assign(document.createElement('input'), { type: 'checkbox', id: f.id });
                const yes = Object.assign(document.createElement('label'), { textContent: 'Yes', htmlFor: f.id });
                cb.addEventListener('change', save);
                el.append(cb, yes);
                break;
            }
            case 'dropdown': {
                el = Object.assign(document.createElement('select'), { id: f.id });
                const blank = Object.assign(document.createElement('option'), { value: '', textContent: '-- Select --' });
                el.appendChild(blank);
                f.options.forEach(o => el.appendChild(Object.assign(document.createElement('option'), { value: o, textContent: o })));
                el.addEventListener('change', save);
                break;
            }
            case 'textarea':
                el = Object.assign(document.createElement('textarea'), { id: f.id, maxLength: 2000 });
                el.addEventListener('input', save);
                break;
            case 'file': {
                el = document.createElement('div');
                const input = Object.assign(document.createElement('input'), { type: 'file', id: f.id, accept: 'image/*' });
                const preview = Object.assign(document.createElement('img'), { className: 'photo-preview hidden', alt: 'Photo preview' });
                input.addEventListener('change', () => this.loadPhoto(f.id, input, preview));
                el.append(input, preview);
                break;
            }
            case 'number':
                el = Object.assign(document.createElement('input'), { type: 'number', id: f.id, inputMode: 'numeric' });
                if (f.min !== undefined) el.min = f.min;
                if (f.max !== undefined) el.max = f.max;
                el.addEventListener('input', save);
                break;
            default:
                el = Object.assign(document.createElement('input'), { type: 'text', id: f.id, maxLength: 50, autocomplete: 'name' });
                el.addEventListener('input', save);
        }
        group.appendChild(el);
        return group;
    }

    loadPhoto(id, input, preview) {
        const file = input.files[0];
        if (!file) { delete this.photos[id]; preview.classList.add('hidden'); return; }
        const url = URL.createObjectURL(file);
        const img = new Image();
        img.onload = () => {
            const scale = Math.min(1, PHOTO_MAX_SIDE / Math.max(img.width, img.height));
            const canvas = document.createElement('canvas');
            canvas.width = Math.round(img.width * scale);
            canvas.height = Math.round(img.height * scale);
            canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
            URL.revokeObjectURL(url);
            this.photos[id] = canvas.toDataURL('image/jpeg', PHOTO_QUALITY);
            preview.src = this.photos[id];
            preview.classList.remove('hidden');
        };
        img.onerror = () => { URL.revokeObjectURL(url); this.showStatus('That file is not a photo this phone can read.', 'error'); };
        img.src = url;
    }

    // ── Data ─────────────────────────────────────────────────────

    collect(tab) {
        const data = { timestamp: new Date().toISOString() };
        this.fieldsByTab[tab].forEach(f => {
            const el = document.getElementById(f.id);
            if (f.type === 'counter') data[f.id] = this.counters[f.id];
            else if (f.type === 'checkbox') data[f.id] = el.checked;
            else if (f.type === 'file') { if (this.photos[f.id]) data[f.id] = this.photos[f.id]; }
            else if (f.type === 'number') data[f.id] = el.value === '' ? '' : Number(el.value);
            else data[f.id] = el.value.trim();
        });
        return data;
    }

    validate(tab, data) {
        return this.fieldsByTab[tab]
            .filter(f => f.required && (data[f.id] === '' || data[f.id] === undefined))
            .map(f => `${f.label} is required`);
    }

    saveDraft(tab) {
        const data = this.collect(tab);
        this.fieldsByTab[tab].filter(f => f.type === 'file').forEach(f => delete data[f.id]);
        store.set('draft:' + tab, data);
    }

    restoreDraft(tab) {
        const data = store.get('draft:' + tab);
        if (!data) return;
        this.fieldsByTab[tab].forEach(f => {
            const v = data[f.id];
            if (v === undefined || v === null) return;
            const el = document.getElementById(f.id);
            if (f.type === 'counter') { this.counters[f.id] = v; document.getElementById(f.id + '-value').textContent = v; }
            else if (f.type === 'checkbox') el.checked = !!v;
            else if (f.type !== 'file') el.value = v;
        });
    }

    reset(afterSubmit) {
        if (!afterSubmit && !confirm('Clear this tab?')) return;
        const tab = this.activeTab;
        const keep = afterSubmit ? KEEP_AFTER_SUBMIT[tab] : [];
        this.fieldsByTab[tab].forEach(f => {
            if (keep.includes(f.id)) return;
            const el = document.getElementById(f.id);
            if (f.type === 'counter') { this.counters[f.id] = 0; document.getElementById(f.id + '-value').textContent = '0'; }
            else if (f.type === 'checkbox') el.checked = false;
            else if (f.type === 'file') {
                delete this.photos[f.id];
                el.value = '';
                el.parentElement.querySelector('.photo-preview').classList.add('hidden');
            } else el.value = '';
        });
        this.saveDraft(tab);
        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    async submit() {
        const tab = this.activeTab;
        const data = this.collect(tab);
        const errors = this.validate(tab, data);
        if (errors.length) { this.showStatus(errors.join('\n'), 'error'); return; }

        const lastMatch = data.match_number;
        this.submitBtn.disabled = true;
        this.showStatus('Sending…', 'loading');
        try {
            const res = await fetch(ENDPOINTS[tab], {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Scout-Code': store.get('scoutCode', '') },
                body: JSON.stringify(data),
            });
            const body = await res.json().catch(() => ({}));
            if (res.status === 401) {
                store.remove('scoutCode');
                this.showForm(false);
                this.showStatus('The scout code changed. Enter the new one, then press Submit again. Your answers are kept.', 'error');
                return;
            }
            if (!res.ok) throw new Error(describeError(body, res.status));

            this.showStatus(body.message || 'Saved.', 'success');
            this.reset(true);
            if (tab === 'tab_match_scouting' && lastMatch) {
                document.getElementById('match_number').value = lastMatch + 1;
                this.saveDraft(tab);
            }
        } catch (err) {
            const msg = err instanceof TypeError ? 'No connection to the server.' : err.message;
            this.showStatus(`Not saved: ${msg} Your answers are still here; press Submit again.`, 'error');
        } finally {
            this.submitBtn.disabled = false;
        }
    }

    showStatus(message, type) {
        this.status.replaceChildren();
        const div = document.createElement('div');
        div.className = `status-message status-${type}`;
        div.style.whiteSpace = 'pre-line';
        div.textContent = message;
        this.status.appendChild(div);
        clearTimeout(this.statusTimer);
        if (type === 'success') this.statusTimer = setTimeout(() => this.status.replaceChildren(), 5000);
        if (type !== 'loading') this.status.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
}

function describeError(body, status) {
    // FastAPI validation errors arrive as a list of {loc, msg}.
    if (Array.isArray(body.detail)) {
        const labels = Object.fromEntries(CONFIG.fields.map(f => [f.id, f.label]));
        return body.detail.map(e => `${labels[e.loc?.at(-1)] || e.loc?.at(-1)}: ${e.msg}`).join('\n') + '\n';
    }
    return (body.detail || `Server error ${status}`) + '.';
}

document.addEventListener('DOMContentLoaded', () => new ScoutingForm());
