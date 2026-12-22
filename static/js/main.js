import './uiHandlers.js';
import './version.js';
import './runTest.js';
import { initializeCSVPicker } from './csvPicker.js';
import { initGauge } from './gauge.js';
import { loadHistory } from './history.js';
import { loadScenarios } from './reports.js';

window.addEventListener('DOMContentLoaded', () => {
    initializeCSVPicker();
    initGauge();
    loadHistory();
    loadScenarios();
});