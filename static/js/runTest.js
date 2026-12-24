import state from './state.js';
import { initGauge, updateGauge } from './gauge.js';
import { loadHistory } from './history.js';
import { loadScenarios } from './reports.js';

const runBtn = document.getElementById('runBtn');
const stopBtn = document.getElementById('stopBtn');
const resultEl = document.getElementById('result');
const statusEl = document.querySelector('.status');

// iperf3 accepts a bitrate suffix (K/M/G) or 0 for unlimited; bare numbers
// would be interpreted as bits/sec, so anything else must be rejected loudly.
const bandwidthRegex = /^0$|^\d+(\.\d+)?[KMG]$/i;

let stoppedByUser = false;

// Terminal-style auto-scroll: follow new output while pinned near the bottom;
// scrolling up to inspect history pauses the auto-follow.
function appendResult(text) {
    const pinned = resultEl.scrollHeight - resultEl.scrollTop - resultEl.clientHeight < 40;
    resultEl.textContent += text;
    if (pinned) resultEl.scrollTop = resultEl.scrollHeight;
}

function setRunning(running) {
    runBtn.disabled = running;
    stopBtn.style.display = running ? '' : 'none';
}

function startStreaming() {
    const units = state.units;
    const eventSource = new EventSource('/stream_iperf');

    eventSource.onmessage = (event) => {
        const value = parseFloat(event.data);

        if (value < 0) {
            // Test finished (completed, stopped, or with an error): show final
            // stats and refresh the persisted history.
            const avg = state.bandwidthCount > 0 ? (state.bandwidthSum / state.bandwidthCount).toFixed(2) : 0;
            statusEl.textContent = stoppedByUser ? 'Stopped' : 'Complete';
            stoppedByUser = false;
            document.querySelector('.avg_speed').textContent = `${avg} ${units}`;
            document.querySelector('.max_speed').textContent = `${state.maxBandwidth.toFixed(2)} ${units}`;
            setRunning(false);
            eventSource.close();
            loadHistory();
            loadScenarios();
            return;
        }

        if (isNaN(value)) {
            // Non-numeric payload: iperf3 error or "server is busy" message.
            statusEl.textContent = 'Error';
            appendResult(event.data + '\n');
            return;
        }

        updateGauge(value);
        state.bandwidthSum += value;
        state.bandwidthCount += 1;
        if (value > state.maxBandwidth) state.maxBandwidth = value;

        statusEl.textContent = 'Running';
        appendResult(event.data + '\n');
    };

    eventSource.onerror = (error) => {
        console.error("Stream error:", error);
        resultEl.textContent = "Error occurred while streaming the output.";
        setRunning(false);
        eventSource.close();
    };
}

stopBtn.addEventListener('click', async () => {
    stopBtn.disabled = true;
    statusEl.textContent = 'Stopping...';
    try {
        const response = await fetch('/stop_iperf', { method: 'POST' });
        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.error || 'Error stopping iPerf3.');
        }
        stoppedByUser = true;
        // The SSE stream ends once iperf3 exits; its handler restores the UI.
    } catch (error) {
        console.error("Stop error:", error);
        appendResult(error.message + '\n');
        statusEl.textContent = 'Error';
        setRunning(false);
    } finally {
        stopBtn.disabled = false;
    }
});

runBtn.addEventListener('click', async () => {
    const target = state.ip;
    const port = state.port;
    const streams = state.streams;
    const bandwidth = state.bandwidth.trim();
    const duration = parseInt(state.duration, 10);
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

    if (!Number.isInteger(duration) || duration < 1 || duration > 3600) {
        resultEl.textContent = 'Duration must be an integer between 1 and 3600 seconds.';
        statusEl.textContent = 'Invalid input';
        return;
    }

    resultEl.textContent = "Running iPerf3...\n";
    resultEl.scrollTop = 0;
    stoppedByUser = false;
    state.bandwidthSum = 0;
    state.bandwidthCount = 0;
    state.maxBandwidth = 0;
    initGauge();

    try {
        const response = await fetch('/run_iperf', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ protocol, mode, streams, duration, target, bandwidth, port, units, test_name: state.testName.trim() })
        });

        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.error || 'Error starting iPerf3.');
        }

        setRunning(true);
        startStreaming();
    } catch (error) {
        console.error("Stream error:", error);
        resultEl.textContent = error.message;
        statusEl.textContent = 'Error';
    }
});

// Re-sync button state after a page reload so a test started before the
// reload can still be observed and stopped.
(async () => {
    try {
        const response = await fetch('/test_status');
        const data = await response.json();
        if (data.running) {
            setRunning(true);
            statusEl.textContent = 'Running';
            startStreaming();
        }
    } catch (error) {
        console.error("Failed to check test status:", error);
    }
})();