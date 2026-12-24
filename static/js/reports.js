// Scenario (log folder) bookkeeping: the Test History "Generate Report" button
// reports the checked scenario folders, or all runs when nothing is checked.

import { loadHistory } from './history.js';

const picker = document.getElementById('scenario-picker');
const listEl = document.getElementById('scenario-list');
const allEl = document.getElementById('scenario-all');
const genBtn = document.getElementById('generateReportBtn');
const datalist = document.getElementById('scenario-options');

function selectedScenarios() {
    return [...listEl.querySelectorAll('input[type="checkbox"]:checked')].map(cb => cb.value);
}

function syncButtons() {
    const selected = selectedScenarios();
    const total = listEl.children.length;
    allEl.checked = total > 0 && selected.length === total;
    allEl.indeterminate = selected.length > 0 && selected.length < total;
    if (selected.length === 0) {
        genBtn.href = '/report';
        genBtn.textContent = 'Generate Report';
        genBtn.title = 'No scenarios selected — the report will include all runs.';
    } else {
        const params = selected.map(s => 'scenario=' + encodeURIComponent(s)).join('&');
        genBtn.href = '/report?' + params;
        genBtn.textContent = `Report Selected (${selected.length})`;
        genBtn.title = selected.join(', ');
    }
}

function buildSessionItem(session) {
    const item = document.createElement('div');
    item.className = 'session-item';

    const time = document.createElement('span');
    time.className = 'session-time';
    time.textContent = session.time ? session.time.slice(5, 16) : '?';

    const type = document.createElement('span');
    type.textContent = `${(session.protocol || '?').toUpperCase()} ${(session.mode || '?').slice(0, 2).toUpperCase()} · ${session.streams}×${session.limit ? ' · ' + session.limit : ''}`;

    const rate = document.createElement('span');
    rate.className = 'session-rate';
    rate.textContent = session.delivered != null ? `${Number(session.delivered).toFixed(1)} Mbps` : '--';

    const jitter = document.createElement('span');
    jitter.className = 'session-jitter';
    jitter.textContent = session.jitter_ms != null ? `${Number(session.jitter_ms).toFixed(2)} ms` : '';

    const status = document.createElement('span');
    status.className = `session-status session-status-${session.status || 'unknown'}`;
    status.textContent = session.status || '?';

    item.append(time, type, rate, jitter, status);
    return item;
}

function renderScenarios(scenarios) {
    listEl.innerHTML = '';
    if (!scenarios.length) {
        picker.style.display = 'none';
        syncButtons();
        return;
    }
    picker.style.display = '';

    scenarios.forEach(sc => {
        const row = document.createElement('div');
        row.className = 'scenario-row';

        const header = document.createElement('div');
        header.className = 'scenario-row-header';

        const caret = document.createElement('span');
        caret.className = 'scenario-caret';
        caret.textContent = '▸';

        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.value = sc.name;
        cb.addEventListener('change', syncButtons);

        const counts = [`${sc.runs} run${sc.runs > 1 ? 's' : ''}`];
        if (sc.stopped) counts.push(`${sc.stopped} stopped`);
        if (sc.error) counts.push(`${sc.error} error`);

        const name = document.createElement('span');
        name.className = 'scenario-name';
        name.textContent = sc.name;
        name.title = sc.name;

        const meta = document.createElement('span');
        meta.className = 'scenario-meta';
        meta.textContent = `${counts.join(' · ')} — ${sc.first ? sc.first.slice(0, 16) : '?'} → ${sc.last ? sc.last.slice(11, 16) : '?'}`;

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'scenario-delete';
        delBtn.textContent = '✕';
        delBtn.title = 'Delete this scenario folder and its runs';
        delBtn.addEventListener('click', async e => {
            e.stopPropagation();
            if (!confirm(`Delete scenario "${sc.name}" and its ${sc.runs} run(s)? This cannot be undone.`)) return;
            delBtn.disabled = true;
            try {
                const response = await fetch('/scenario/delete', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name: sc.name })
                });
                if (!response.ok) {
                    const errorData = await response.json();
                    throw new Error(errorData.error || 'Delete failed.');
                }
                await loadScenarios();
                loadHistory();
            } catch (error) {
                alert(error.message);
                delBtn.disabled = false;
            }
        });

        header.append(caret, cb, name, meta, delBtn);

        const sessionList = document.createElement('div');
        sessionList.className = 'session-list';
        (sc.sessions || []).forEach(session => sessionList.appendChild(buildSessionItem(session)));

        // Clicking the header (but not the checkbox) expands/collapses the folder.
        header.addEventListener('click', e => {
            if (e.target === cb) return;
            row.classList.toggle('open');
            caret.textContent = row.classList.contains('open') ? '▾' : '▸';
        });

        row.append(header, sessionList);
        listEl.appendChild(row);
    });

    datalist.innerHTML = '';
    scenarios.forEach(sc => {
        const opt = document.createElement('option');
        opt.value = sc.name;
        datalist.appendChild(opt);
    });

    syncButtons();
}

allEl.addEventListener('change', () => {
    listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.checked = allEl.checked; });
    syncButtons();
});

async function loadScenarios() {
    try {
        const response = await fetch('/scenarios');
        const data = await response.json();
        renderScenarios(data.scenarios || []);
    } catch (error) {
        console.error('Failed to load scenarios:', error);
    }
}

export { loadScenarios };