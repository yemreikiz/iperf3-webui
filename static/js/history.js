import state from './state.js';

// Multipliers to convert stored Mbps values into the selected display unit.
const UNIT_MULTIPLIERS = { Kbps: 1000, Mbps: 1, Gbps: 0.001 };

function formatMbps(value) {
    if (value === '' || value === null || value === undefined) return '--';
    const mbps = parseFloat(value);
    if (isNaN(mbps)) return value;
    const converted = mbps * (UNIT_MULTIPLIERS[state.units] || 1);
    return `${converted.toFixed(2)} ${state.units}`;
}

function addCell(row, text, className) {
    const td = document.createElement('td');
    td.textContent = text;
    if (className) td.className = className;
    row.appendChild(td);
}

function renderHistory(results) {
    const tbody = document.querySelector('#historyTable tbody');
    if (!tbody) return;
    tbody.innerHTML = '';

    if (results.length === 0) {
        const row = document.createElement('tr');
        addCell(row, 'No tests recorded yet.', 'history-empty');
        row.firstChild.colSpan = 9;
        tbody.appendChild(row);
        return;
    }

    results.forEach((result) => {
        const row = document.createElement('tr');
        const type = `${(result.protocol || '').toUpperCase()} / ${(result.mode || '').toUpperCase()}`;
        const limit = result.bandwidth_limit ? `${result.bandwidth_limit}/stream` : '--';

        addCell(row, result.timestamp);
        addCell(row, result.test_name || '--');
        addCell(row, result.target);
        addCell(row, type);
        addCell(row, result.streams);
        addCell(row, limit);
        addCell(row, formatMbps(result.avg_mbps));
        addCell(row, formatMbps(result.max_mbps));

        const statusText = result.status === 'ok'
            ? 'OK'
            : `Error${result.error ? `: ${result.error}` : ''}`;
        addCell(row, statusText, result.status === 'ok' ? 'status-ok' : 'status-error');

        tbody.appendChild(row);
    });
}

async function loadHistory() {
    const tbody = document.querySelector('#historyTable tbody');
    if (!tbody) return;
    try {
        const response = await fetch('/results?limit=25');
        const data = await response.json();
        renderHistory(data.results || []);
    } catch (error) {
        console.error('Failed to load test history:', error);
    }
}

export { loadHistory };