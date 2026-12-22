import state from './state.js';

document.getElementById('test-name').addEventListener('input', () => {
    state.testName = document.getElementById('test-name').value;
});

document.getElementById('target').addEventListener('input', () => {
    state.ip = document.getElementById('target').value;
    // console.log('Updated IP:', state.ip);
});

document.getElementById('port').addEventListener('input', () => {
    state.port = document.getElementById('port').value;
    // console.log('Updated port:', state.port);
});

document.getElementById('streams').addEventListener('input', () => {
    state.streams = document.getElementById('streams').value;
    // console.log('Updated streams:', state.streams);
});

document.getElementById('duration').addEventListener('input', () => {
    state.duration = document.getElementById('duration').value;
});

document.getElementById('bandwidth').addEventListener('input', () => {
    state.bandwidth = document.getElementById('bandwidth').value;
    updateBandwidthTotalHint();
});

// iperf3 applies -b per stream, so surface the resulting total to avoid
// surprises like "50M" with 8 streams producing ~400 Mbit/s in aggregate.
function updateBandwidthTotalHint() {
    const hintEl = document.getElementById('bandwidth-total');
    if (!hintEl) return;

    const value = document.getElementById('bandwidth').value.trim();
    const streams = parseInt(document.getElementById('streams').value, 10) || 1;
    const match = value.match(/^(\d+(?:\.\d+)?)([KMG])$/i);

    if (!match) {
        hintEl.textContent = value === '0'
            ? 'No limit — iperf3 will use the maximum available bandwidth.'
            : '';
        return;
    }

    const suffix = { K: 'Kbits', M: 'Mbits', G: 'Gbits' }[match[2].toUpperCase()];
    const perStream = parseFloat(match[1]);
    hintEl.textContent = `Total limit: ${(perStream * streams).toFixed(1)} ${suffix}/sec (${streams} stream${streams > 1 ? 's' : ''} × ${perStream}${match[2].toUpperCase()} — iperf3 limits each stream separately).`;
}

document.getElementById('streams').addEventListener('input', updateBandwidthTotalHint);
updateBandwidthTotalHint();



document.getElementById('uploadBtn').addEventListener('click', () => {
    document.getElementById('uploadBtn').classList.add('active');
    document.getElementById('downloadBtn').classList.remove('active');
    state.mode = 'upload';
    console.log('Selected mode: Upload');
});

document.getElementById('downloadBtn').addEventListener('click', () => {
    document.getElementById('downloadBtn').classList.add('active');
    document.getElementById('uploadBtn').classList.remove('active');
    state.mode = 'download';
    console.log('Selected mode: Download');
});

document.getElementById('tcpBtn').addEventListener('click', () => {
    document.getElementById('tcpBtn').classList.add('active');
    document.getElementById('udpBtn').classList.remove('active');
    state.protocol = 'tcp';
    document.getElementById('bandwidth-field').style.display = 'none';
});

document.getElementById('udpBtn').addEventListener('click', () => {
    document.getElementById('udpBtn').classList.add('active');
    document.getElementById('tcpBtn').classList.remove('active');
    state.protocol = 'udp';
    document.getElementById('bandwidth-field').style.display = '';
});

['Kbits', 'Mbits', 'Gbits'].forEach(unit => {
    document.getElementById(unit).addEventListener('click', () => {
        ['Kbits', 'Mbits', 'Gbits'].forEach(u => document.getElementById(u).classList.remove('active'));
        document.getElementById(unit).classList.add('active');

        state.units = unit.replace('bits', 'bps');
        document.querySelector(".units").textContent = unit.replace('bits', 'bps');
        console.log(`Selected units: ${state.units.replace('bits', 'bps')}`);
    });
});
