import state from './state.js';
import { initGauge, updateGauge } from './gauge.js';
import { loadHistory } from './history.js';

const runBtn = document.getElementById('runBtn');
const resultEl = document.getElementById('result');
const statusEl = document.querySelector('.status');

// iperf3 accepts a bitrate suffix (K/M/G) or 0 for unlimited; bare numbers
// would be interpreted as bits/sec, so anything else must be rejected loudly.
const bandwidthRegex = /^0$|^\d+(\.\d+)?[KMG]$/i;

runBtn.addEventListener('click', async () => {
    const target = state.ip;
    const port = state.port;
    const streams = state.streams;
    const bandwidth = state.bandwidth.trim();
    const protocol = state.protocol;
    const mode = state.mode;
    const units = state.units;

    if (!target) {
        resultEl.textContent = 'Target is required.';
        statusEl.textContent = 'Invalid input';
        return;
    }

    if (!bandwidthRegex.test(bandwidth)) {
        resultEl.textContent = `Invalid bandwidth value "${bandwidth}". Use a value like 50M, 1G, or 0 for unlimited.`;
        statusEl.textContent = 'Invalid input';
        return;
    }

    resultEl.textContent = "Running iPerf3...\n";
    state.bandwidthSum = 0;
    state.bandwidthCount = 0;
    state.maxBandwidth = 0;
    initGauge();

    try {
        const response = await fetch('/run_iperf', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ protocol, mode, streams, target, bandwidth, port, units, test_name: state.testName.trim() })
        });

        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.error || 'Error starting iPerf3.');
        }

        let eventSource = new EventSource('/stream_iperf');

        eventSource.onmessage = (event) => {
            const value = parseFloat(event.data);

            if (value < 0) {
                // Test finished (successfully or with an error): show final stats
                // and refresh the persisted history.
                const avg = state.bandwidthCount > 0 ? (state.bandwidthSum / state.bandwidthCount).toFixed(2) : 0;
                statusEl.textContent = 'Complete';
                document.querySelector('.avg_speed').textContent = `${avg} ${units}`;
                document.querySelector('.max_speed').textContent = `${state.maxBandwidth.toFixed(2)} ${units}`;
                eventSource.close();
                loadHistory();
                return;
            }

            if (isNaN(value)) {
                // Non-numeric payload: iperf3 error or "server is busy" message.
                statusEl.textContent = 'Error';
                resultEl.textContent += event.data + '\n';
                return;
            }

            updateGauge(value);
            state.bandwidthSum += value;
            state.bandwidthCount += 1;
            if (value > state.maxBandwidth) state.maxBandwidth = value;

            statusEl.textContent = 'Running';
            resultEl.textContent += event.data + '\n';
        };

        eventSource.onerror = (error) => {
            console.error("Stream error:", error);
            resultEl.textContent = "Error occurred while streaming the output.";
            eventSource.close();
        };
    } catch (error) {
        console.error("Stream error:", error);
        resultEl.textContent = error.message;
        statusEl.textContent = 'Error';
    }
});