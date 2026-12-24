import csv
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime

import requests
import yaml
from flask import Flask, Response, jsonify, render_template, request, send_file

import report as report_gen

app = Flask(__name__)

RESULTS_DIR = "results"
LOGS_DIR = "logs"
RESULTS_CSV = os.path.join(RESULTS_DIR, "results.csv")
CSV_FIELDS = [
    "timestamp", "test_name", "scenario", "target", "port", "protocol", "mode",
    "streams", "duration_s", "bandwidth_limit", "avg_mbps", "max_mbps",
    "receiver_mbps", "jitter_ms", "lost_datagrams", "status", "error", "log_file",
]

bandwidth_pattern = r"(\d+\.\d+|\d+) (K|M|G)bits/sec"
bandwidth_input_pattern = re.compile(r"^0$|^\d+(?:\.\d+)?[KMG]$", re.IGNORECASE)
bitrate_pattern = re.compile(r"(\d+\.?\d*)\s*(K|M|G)bits/sec")
udp_stats_pattern = re.compile(r"(\d+\.?\d*)\s*ms\s+(\d+)/(\d+)")

UNIT_FACTORS = {"Kbps": 1_000, "Mbps": 1_000_000, "Gbps": 1_000_000_000}

active_test = None
active_test_lock = threading.Lock()


class IperfTest:
    def __init__(self, params):
        self.params = params
        self.queue = queue.Queue()
        self.done = threading.Event()
        self.raw_lines = []
        self.command = []
        self.returncode = None
        self.process = None
        self.stopped = False


def convert_bandwidth(value, target_unit="Mbps"):
    """Convert an iperf3 bitrate string (e.g. '942 Mbits/sec') to target_unit."""
    match = bitrate_pattern.search(value)
    if not match:
        return 0.0

    number, unit = match.groups()
    source_unit = unit + "bps"
    if source_unit not in UNIT_FACTORS or target_unit not in UNIT_FACTORS:
        return 0.0

    return float(number) * UNIT_FACTORS[source_unit] / UNIT_FACTORS[target_unit]


@app.route("/")
def index():
    with open("env.yaml") as f:
        config = yaml.safe_load(f)
    logos = config.get("logos", [])
    theme = config.get("theme", {})

    default_target = ""
    return render_template(
        "index.html", default_target=default_target, logos=logos, theme=theme
    )

@app.route("/test")
def test():
    with open("env.yaml") as f:
        config = yaml.safe_load(f)
    logos = config.get("logos", [])
    theme = config.get("theme", {})

    default_target = ""
    return render_template(
        "test.html", default_target=default_target, logos=logos, theme=theme
    )

@app.route("/proxy/iperf3-csv")
def proxy_csv():
    url = "https://export.iperf3serverlist.net/maddydev-glitch.csv"
    resp = requests.get(url)
    return Response(resp.content, content_type="text/csv")


@app.route("/run_iperf", methods=["POST"])
def run_iperf():
    global active_test
    data = request.get_json()
    if not data:
        return jsonify({"error": "Invalid input: No JSON provided"}), 400

    protocol = data.get("protocol")
    mode = data.get("mode")
    target = str(data.get("target") or "").strip()
    test_name = str(data.get("test_name") or "").strip()[:60]
    port = data.get("port", "5201")
    bandwidth = str(data.get("bandwidth", "0")).strip()
    selected_unit = data.get("units", "Mbps")

    try:
        streams = int(data.get("streams", 1))
    except (TypeError, ValueError):
        return jsonify({"error": "Streams must be a positive integer."}), 400

    try:
        duration = int(data.get("duration", 10))
    except (TypeError, ValueError):
        return jsonify({"error": "Duration must be a positive integer number of seconds."}), 400

    if not 1 <= duration <= 3600:
        return jsonify({"error": "Duration must be between 1 and 3600 seconds."}), 400

    if not target:
        return jsonify({"error": "Target is required."}), 400

    if protocol not in ["tcp", "udp"]:
        return jsonify({"error": 'Invalid protocol. Must be "tcp" or "udp".'}), 400

    if mode not in ["upload", "download"]:
        return jsonify({"error": 'Invalid mode. Must be "upload" or "download".'}), 400

    if streams < 1:
        return jsonify({"error": "Streams must be a positive integer."}), 400

    try:
        if not 1 <= int(port) <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "Port must be a number between 1 and 65535."}), 400

    if not bandwidth_input_pattern.match(bandwidth):
        return jsonify(
            {"error": "Invalid bandwidth. Use a value like 50M, 1G, or 0 for unlimited."}
        ), 400

    params = {
        "target": target,
        "test_name": test_name,
        "port": int(port),
        "streams": streams,
        "duration": duration,
        "protocol": protocol,
        "mode": mode,
        "bandwidth": bandwidth,
        "unit": selected_unit if selected_unit in UNIT_FACTORS else "Mbps",
    }

    with active_test_lock:
        if active_test is not None and not active_test.done.is_set():
            return jsonify({"error": "A test is already running."}), 409
        test = IperfTest(params)
        active_test = test

    threading.Thread(target=_run_iperf, args=(test,), daemon=True).start()

    return jsonify({"status": "iperf3 started"}), 200


@app.route("/stop_iperf", methods=["POST"])
def stop_iperf():
    test = active_test
    if test is None or test.done.is_set():
        return jsonify({"error": "No test is running."}), 404

    test.stopped = True
    process = test.process
    if process is not None and process.poll() is None:
        process.terminate()
        # Give iperf3 a moment to flush its summary; SIGTERM alone can leave
        # partial output if we reap it too aggressively.
        for _ in range(50):
            if process.poll() is not None:
                break
            time.sleep(0.1)
        else:
            process.kill()

    return jsonify({"status": "stopping"}), 200


@app.route("/test_status", methods=["GET"])
def test_status():
    test = active_test
    running = test is not None and not test.done.is_set()
    return jsonify({"running": running}), 200


def _run_iperf(test):
    params = test.params
    cmd = ["iperf3", "-c", params["target"], "-p", str(params["port"]), "-P", str(params["streams"]), "-t", str(params["duration"])]
    if params["protocol"] == "udp":
        cmd += ["-u", "-b", params["bandwidth"]]
    elif params["bandwidth"] != "0":
        # Recent iperf3 paces TCP senders with -b as well; older versions ignore it.
        cmd += ["-b", params["bandwidth"]]
    if params["mode"] == "download":
        cmd.append("-R")
    cmd.append("--forceflush")
    test.command = cmd

    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        test.queue.put(f"iperf3: error - failed to start: {exc}")
        test.returncode = -1
        test.done.set()
        _record_result(test)
        return

    test.process = process

    for line in process.stdout:
        line = line.strip()
        if not line:
            continue
        test.raw_lines.append(line)
        test.queue.put(line)

    process.wait()
    test.returncode = process.returncode
    test.done.set()
    _record_result(test)


def _stream_payload(line, streams, unit):
    """Turn one iperf3 output line into an SSE payload, or None to skip it."""
    if "iperf3: error" in line:
        return line
    if "server is busy" in line or "unable to send control message" in line:
        return line

    match = re.search(bandwidth_pattern, line)
    if not match:
        return None

    if "[SUM]" in line:
        if "sender" in line:
            return None
        return convert_bandwidth(match.group(0), unit)

    if streams == 1 and "sender" not in line and "receiver" not in line:
        return convert_bandwidth(match.group(0), unit)

    return None


@app.route("/stream_iperf", methods=["GET"])
def stream_iperf():
    test = active_test

    def generate_output():
        if test is None:
            yield "data: -1\n\n"
            return

        streams = test.params["streams"]
        unit = test.params["unit"]

        while True:
            try:
                line = test.queue.get(timeout=0.1)
            except queue.Empty:
                if test.done.is_set():
                    break
                continue

            payload = _stream_payload(line, streams, unit)
            if payload is not None:
                yield f"data: {payload}\n\n"

        yield "data: -1\n\n"

    return Response(generate_output(), content_type="text/event-stream")


def _sanitize_name(name):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def _ensure_csv_schema():
    """Rewrite results.csv with the current header if it was written by an older version."""
    if not os.path.exists(RESULTS_CSV):
        return
    with open(RESULTS_CSV, newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        old_rows = list(reader)
    if header == CSV_FIELDS:
        return
    with open(RESULTS_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for old_row in old_rows:
            mapped = dict(zip(header or [], old_row))
            if not mapped.get("scenario"):
                # Older rows predate scenario folders; derive from the test name.
                mapped["scenario"] = _sanitize_name(mapped.get("test_name") or "") or "unnamed"
            writer.writerow({field: mapped.get(field, "") for field in CSV_FIELDS})


def _migrate_flat_logs():
    """One-time move of flat logs/ files into logs/<scenario>/ subfolders.

    Uses results.csv as the source of truth for which scenario each log
    belongs to; logs not referenced by the CSV are left in place.
    """
    if not os.path.exists(RESULTS_CSV):
        return
    with open(RESULTS_CSV, newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    moved = False
    for row in rows:
        log_file = (row.get("log_file") or "").strip()
        if not log_file or "/" in log_file or os.sep in log_file:
            continue  # already scenario-qualified (or empty)
        src = os.path.join(LOGS_DIR, log_file)
        if not os.path.exists(src):
            continue
        scenario = row.get("scenario") or _sanitize_name(row.get("test_name") or "") or "unnamed"
        dst_dir = os.path.join(LOGS_DIR, scenario)
        os.makedirs(dst_dir, exist_ok=True)
        shutil.move(src, os.path.join(dst_dir, log_file))
        row["log_file"] = f"{scenario}/{log_file}"
        moved = True
    if moved:
        with open(RESULTS_CSV, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore", restval="")
            writer.writeheader()
            writer.writerows(rows)


def _record_result(test):
    """Parse the finished test's output, then write the summary CSV row and raw log."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)
    _ensure_csv_schema()

    params = test.params
    now = datetime.now()
    safe_target = _sanitize_name(params["target"])
    safe_name = _sanitize_name(params["test_name"])
    scenario = safe_name or "unnamed"
    name_suffix = f"_{safe_name}" if safe_name else ""
    log_name = f"{now.strftime('%Y%m%d_%H%M%S')}_{params['protocol']}_{params['mode']}_{safe_target}{name_suffix}.log"

    try:
        log_dir = os.path.join(LOGS_DIR, scenario)
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, log_name), "w") as f:
            f.write("# command: " + " ".join(test.command) + "\n")
            f.write("\n".join(test.raw_lines) + "\n")
        log_ref = f"{scenario}/{log_name}"
    except OSError:
        log_ref = ""

    receiver_rates = []
    interval_rates = []
    final_receiver = None
    for line in test.raw_lines:
        match = re.search(bandwidth_pattern, line)
        if not match:
            continue
        if params["streams"] > 1 and "[SUM]" not in line:
            continue
        rate = convert_bandwidth(match.group(0), "Mbps")
        if "receiver" in line:
            receiver_rates.append(rate)
            final_receiver = line
        elif "sender" not in line:
            interval_rates.append(rate)

    jitter = ""
    lost = ""
    if params["protocol"] == "udp" and final_receiver:
        stats = udp_stats_pattern.search(final_receiver)
        if stats:
            jitter, lost = stats.group(1), stats.group(2)

    error_line = ""
    for line in reversed(test.raw_lines):
        if "iperf3: error" in line or "unable to" in line:
            error_line = line
            break

    # A stopped test keeps whatever interval stats it collected; iperf3 is
    # killed before printing the final receiver summary, so receiver-side
    # values (and UDP jitter/loss) may be missing.
    if test.stopped:
        status = "stopped"
    elif test.returncode == 0 and receiver_rates:
        status = "ok"
    else:
        status = "error"
    if status == "error" and not error_line:
        error_line = f"iperf3 exited with code {test.returncode}"

    row = {
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
        "test_name": params["test_name"],
        "scenario": scenario,
        "target": params["target"],
        "port": params["port"],
        "protocol": params["protocol"],
        "mode": params["mode"],
        "streams": params["streams"],
        "duration_s": params["duration"],
        "bandwidth_limit": params["bandwidth"] if params["protocol"] == "udp" or params["bandwidth"] != "0" else "",
        "avg_mbps": round(sum(interval_rates) / len(interval_rates), 2) if interval_rates else "",
        "max_mbps": round(max(interval_rates), 2) if interval_rates else "",
        "receiver_mbps": round(receiver_rates[-1], 2) if receiver_rates else "",
        "jitter_ms": jitter,
        "lost_datagrams": lost,
        "status": status,
        "error": error_line,
        "log_file": log_ref,
    }

    write_header = not os.path.exists(RESULTS_CSV) or os.path.getsize(RESULTS_CSV) == 0
    with open(RESULTS_CSV, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


@app.route("/results", methods=["GET"])
def get_results():
    limit = request.args.get("limit", default=25, type=int)
    results = []
    if os.path.exists(RESULTS_CSV):
        with open(RESULTS_CSV, newline="") as f:
            results = list(csv.DictReader(f))
    results.reverse()
    return jsonify({"results": results[:limit]}), 200


@app.route("/report", methods=["GET"])
def generate_report():
    scenarios = [s.strip() for s in request.args.getlist("scenario") if s.strip()]
    if not scenarios:
        # Legacy links from before scenario folders used the raw test name.
        legacy_name = (request.args.get("name") or "").strip()
        if legacy_name:
            scenarios = [_sanitize_name(legacy_name)]
    runs = report_gen.load_runs(scenarios or None)
    if not scenarios:
        label = "All Runs"
    elif len(scenarios) == 1:
        label = scenarios[0]
    else:
        label = f"{len(scenarios)} scenarios"
    return render_template(
        "report.html",
        runs=runs,
        run_label=", ".join(scenarios),
        title=f"Throughput Report — {label}",
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


@app.route("/scenarios", methods=["GET"])
def list_scenarios():
    return jsonify({"scenarios": report_gen.scenarios_summary()}), 200


@app.route("/scenario/delete", methods=["POST"])
def delete_scenario():
    global active_test
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Scenario name is required."}), 400

    scenario_dir = os.path.normpath(os.path.join(LOGS_DIR, name))
    logs_root = os.path.abspath(LOGS_DIR)
    if os.path.abspath(scenario_dir) == logs_root or not os.path.abspath(scenario_dir).startswith(logs_root + os.sep):
        return jsonify({"error": "Invalid scenario name."}), 400
    if not os.path.isdir(scenario_dir):
        return jsonify({"error": "Scenario folder does not exist."}), 404

    with active_test_lock:
        if active_test is not None and not active_test.done.is_set():
            running_scenario = _sanitize_name(active_test.params["test_name"]) or "unnamed"
            if running_scenario == name:
                return jsonify({"error": "Cannot delete the scenario of the running test."}), 409

    deleted_rows = 0
    if os.path.exists(RESULTS_CSV):
        with open(RESULTS_CSV, newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            rows = list(reader)
        kept = [row for row in rows if report_gen.scenario_of(row) != name]
        deleted_rows = len(rows) - len(kept)
        with open(RESULTS_CSV, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore", restval="")
            writer.writeheader()
            writer.writerows(kept)

    shutil.rmtree(scenario_dir)
    return jsonify({"status": "deleted", "runs_removed": deleted_rows}), 200


@app.route("/results/export", methods=["GET"])
def export_results():
    if not os.path.exists(RESULTS_CSV):
        return jsonify({"error": "No results recorded yet."}), 404
    return send_file(
        RESULTS_CSV,
        mimetype="text/csv",
        as_attachment=True,
        download_name="iperf3-results.csv",
    )


@app.route("/iperf_version", methods=["GET"])
def iperf_version():
    def get_iperf_version():
        cmd = "iperf3 -v | head -n 1"
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, shell=True
        )
        output, _ = process.communicate()
        return output.strip()

    def get_host_name_of_client():
        cmd = "hostname"
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, shell=True
        )
        output, _ = process.communicate()
        return output.strip()

    version = (
        str(get_iperf_version())
        + " client running on: "
        + str(get_host_name_of_client())
    )
    return jsonify({"version": version}), 200

if __name__ == "__main__":
    _ensure_csv_schema()
    _migrate_flat_logs()
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() in ["true", "1", "t"]
    app.run(host="0.0.0.0", port=5000, debug=debug_mode)