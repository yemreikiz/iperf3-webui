// Scenario (log folder) bookkeeping: the Test History "Generate Report" button
// reports the checked scenario folders, or all runs when nothing is checked.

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

function renderScenarios(scenarios) {
    listEl.innerHTML = '';
    if (!scenarios.length) {
        picker.style.display = 'none';
        syncButtons();
        return;
    }
    picker.style.display = '';

    scenarios.forEach(sc => {
        const label = document.createElement('label');
        label.className = 'scenario-item';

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

        const meta = document.createElement('span');
        meta.className = 'scenario-meta';
        meta.textContent = `${counts.join(' · ')} — ${sc.first ? sc.first.slice(0, 16) : '?'} → ${sc.last ? sc.last.slice(11, 16) : '?'}`;

        label.append(cb, name, meta);
        listEl.appendChild(label);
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