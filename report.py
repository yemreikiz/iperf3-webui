"""Build interactive HTML analysis reports from recorded iperf3 results.

Reads results/results.csv (and the raw logs it references), parses per-interval
throughput/jitter/loss data, and exposes the rows as JSON for templates/report.html.
"""
import csv
import os
import re

RESULTS_CSV = os.path.join("results", "results.csv")
LOGS_DIR = "logs"

INTERVAL_RE = re.compile(
    r"^\[\s*(?:SUM|\d+)\]\s+(\d+\.\d+)-(\d+\.\d+)\s+sec\s+(\d+(?:\.\d+)?)\s+(KBytes|MBytes|GBytes|Bytes|Kbits|Mbits|Gbits|bits)\s+([\d.]+)\s+(bits/sec|Mbits/sec|Gbits/sec|Kbits/sec|bits)\s*(.*)",
)


def _to_mbps(value, unit):
    unit = unit.strip()
    if unit in ("Mbits/sec", "Mbits"):
        return float(value)
    if unit in ("Gbits/sec", "Gbits"):
        return float(value) * 1000
    if unit in ("Kbits/sec", "Kbits"):
        return float(value) / 1000
    if unit in ("bits/sec", "bits"):
        return float(value) / 1_000_000
    return float(value)


def parse_log(path):
    """Extract per-interval throughput (plus jitter/loss/retransmits) and summaries."""
    with open(path) as f:
        lines = f.readlines()
    intervals = []
    receiver = {}
    sender = {}
    in_receiver_section = False
    is_tcp = any("Retr" in line for line in lines)
    has_sum = any(line.lstrip().startswith("[SUM]") for line in lines)
    for idx, raw in enumerate(lines):
        line = raw.rstrip("\n")
        m = INTERVAL_RE.match(line)
        if not m:
            if "Jitter" in line and "Lost/Total" in line and idx > 0 and "---" in lines[idx - 1].replace(" ", ""):
                in_receiver_section = True
            continue
        start = float(m.group(1))
        end = float(m.group(2))
        mbps = _to_mbps(m.group(5), m.group(6))
        rest = m.group(7).strip()
        if line.lstrip().startswith("[SUM]"):
            if "sender" in rest:
                sender = {"mbps": mbps, "start": start, "end": end}
            elif "receiver" in rest:
                receiver = {"mbps": mbps, "start": start, "end": end}
            elif re.fullmatch(r"\d+", rest):
                intervals.append({"t": round(end, 2), "mbps": round(mbps, 2), "retr": int(rest)})
            continue
        if "receiver" in rest:
            receiver = {"mbps": mbps, "start": start, "end": end}
            continue
        if "sender" in rest:
            sender = {"mbps": mbps, "start": start, "end": end}
            continue
        if in_receiver_section:
            iv = {"t": round(end, 2), "mbps": round(mbps, 2)}
            jm = re.search(r"([\d.]+)\s*ms", rest)
            lm = re.search(r"(\d+)/(\d+)\s+\((\d+)%\)", rest)
            if jm:
                iv["jitter"] = float(jm.group(1))
            if lm:
                iv["lost"] = int(lm.group(1))
                iv["total"] = int(lm.group(2))
                iv["lost_pct"] = float(lm.group(3))
            intervals.append(iv)
        elif not (is_tcp and has_sum and not line.lstrip().startswith("[SUM]")):
            intervals.append({"t": round(end, 2), "mbps": round(mbps, 2)})
    return {"intervals": intervals, "receiver": receiver, "sender": sender}


def _num(value, cast=float):
    if value is None or value == "":
        return None
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def scenario_of(row):
    """Scenario (folder) a row belongs to; falls back to the sanitized test name."""
    scenario = (row.get("scenario") or "").strip()
    if scenario:
        return scenario
    return re.sub(r"[^A-Za-z0-9_.-]", "_", (row.get("test_name") or "").strip()) or "unnamed"


def _resolve_log_path(log_ref):
    """Resolve a CSV log_file value to a path inside LOGS_DIR, or None.

    Handles both scenario-qualified refs ("scenario/file.log") and legacy
    flat refs ("file.log"), and refuses paths escaping LOGS_DIR.
    """
    if not log_ref:
        return None
    path = os.path.normpath(os.path.join(LOGS_DIR, log_ref))
    if os.path.commonpath([os.path.abspath(path), os.path.abspath(LOGS_DIR)]) != os.path.abspath(LOGS_DIR):
        return None
    return path if os.path.exists(path) else None


def load_runs(scenarios=None):
    """Report entries for results.csv rows, optionally filtered by scenario name(s)."""
    if not os.path.exists(RESULTS_CSV):
        return []
    wanted = set(scenarios) if scenarios else None
    entries = []
    with open(RESULTS_CSV, newline="") as f:
        for row in csv.DictReader(f):
            if wanted is not None and scenario_of(row) not in wanted \
                    and (row.get("test_name") or "") not in wanted:
                continue
            entry = {
                "time": row.get("timestamp", ""),
                "name": row.get("test_name", ""),
                "scenario": scenario_of(row),
                "target": row.get("target", ""),
                "protocol": row.get("protocol", ""),
                "mode": row.get("mode", ""),
                "streams": _num(row.get("streams"), int) or 1,
                "duration": _num(row.get("duration_s"), int),
                "limit": row.get("bandwidth_limit", ""),
                "avg_mbps": _num(row.get("avg_mbps")),
                "max_mbps": _num(row.get("max_mbps")),
                "receiver_mbps": _num(row.get("receiver_mbps")),
                "jitter_ms": _num(row.get("jitter_ms")),
                "lost": _num(row.get("lost_datagrams"), int),
                "status": row.get("status", ""),
                "error": row.get("error", ""),
                "intervals": [],
            }
            if entry["status"] in ("ok", "stopped"):
                path = _resolve_log_path(row.get("log_file", ""))
                if path:
                    try:
                        entry["intervals"] = parse_log(path)["intervals"]
                    except OSError:
                        pass
            entries.append(entry)
    entries.sort(key=lambda e: e["time"])
    return entries


def scenarios_summary():
    """Per-scenario run counts, time range, and per-session summaries for the UI."""
    if not os.path.exists(RESULTS_CSV):
        return []
    groups = {}
    with open(RESULTS_CSV, newline="") as f:
        for row in csv.DictReader(f):
            name = scenario_of(row)
            group = groups.setdefault(name, {
                "name": name, "runs": 0, "ok": 0, "stopped": 0, "error": 0,
                "first": None, "last": None, "sessions": [],
            })
            group["runs"] += 1
            status = (row.get("status") or "").strip()
            if status in ("ok", "stopped", "error"):
                group[status] += 1
            timestamp = row.get("timestamp") or ""
            if group["first"] is None or timestamp < group["first"]:
                group["first"] = timestamp
            if group["last"] is None or timestamp > group["last"]:
                group["last"] = timestamp
            receiver = _num(row.get("receiver_mbps"))
            group["sessions"].append({
                "time": timestamp,
                "protocol": row.get("protocol", ""),
                "mode": row.get("mode", ""),
                "streams": _num(row.get("streams"), int) or 1,
                "limit": row.get("bandwidth_limit", ""),
                "delivered": receiver if receiver is not None else _num(row.get("avg_mbps")),
                "jitter_ms": _num(row.get("jitter_ms")),
                "status": status,
            })
    for group in groups.values():
        group["sessions"].sort(key=lambda s: s["time"])
    return sorted(groups.values(), key=lambda g: g["name"])