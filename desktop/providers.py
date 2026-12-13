"""Quota sources for the Windows and Linux desktop client."""
from dataclasses import dataclass
from datetime import datetime
import http.client
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

AGY = "Antigravity"
COMBINED = "AGY + Claude"
CODEX = "Codex"
CLAUDE = "Claude Code"
BUILTINS = (AGY, COMBINED, CODEX, CLAUDE)
WINDOWS = {"weekly": "Weekly", "fiveHour": "5 hours", "daily": "Daily"}
ROOT = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME") or
            Path.home() / ".config") / "UsageLimits"
CACHE = ROOT / "claude.json"
MAX_CLI_BYTES = 1_048_576


def store(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(json.dumps(value, allow_nan=False).encode())
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def read_json_object(stream, limit=65536):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input too large")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def number(n):
    if type(n) not in (int, float) or not math.isfinite(n):
        raise ValueError("Invalid number")
    return n


def timestamp(value):
    if value is None:
        return None
    if isinstance(value, str):
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError("Expected timezone")
        return date.timestamp()
    return number(value)


@dataclass(frozen=True)
class Limit:
    window: str
    left: float
    reset: float | None = None
    pool: str = ""

    def value(self):
        if self.reset is not None and time.time() >= self.reset:
            return None
        return max(0, min(100, self.left))

    def countdown(self):
        if self.reset is None:
            return ""
        minutes = math.ceil((self.reset - time.time()) / 60)
        if minutes <= 0:
            return "Awaiting update"
        if minutes >= 1440:
            return f"Resets in {minutes // 1440}d {minutes % 1440 // 60}h"
        return f"Resets in {minutes // 60}h {minutes % 60}m"


def percentage(value):
    if value is None:
        return "—"
    if 0 < value < 1:
        return "<1%"
    if 99 < value < 100:
        return ">99%"
    return f"{int(value + 0.5)}%"


def validate_source(source):
    if not source or any(ord(c) < 32 for c in source):
        raise ValueError("Enter a file path or a direct HTTPS URL")
    if Path(source).is_absolute():
        if source.startswith(("//", "\\\\")) or not Path(source).is_file():
            raise ValueError("Choose a local JSON file")
        return None
    url = urlsplit(source)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or any(c in source for c in "?#\\ ") or url.port == 0):
        raise ValueError("Use direct HTTPS without credentials, queries or fragments")
    return url


def feed(source):
    url = validate_source(source)
    if url is None:
        with open(source, "rb") as f:
            data = read_json_object(f)
    else:
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=15)
        try:
            conn.request("GET", url.path or "/", headers={"Accept": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("Feed request failed")
            data = read_json_object(response)
        finally:
            conn.close()
    limits = []
    for key in ("weekly", "fiveHour"):
        if key not in data:
            continue
        value = number(data[key])
        if not 0 <= value <= 100:
            raise ValueError("Percentage out of range")
        limits.append(Limit(key, value, timestamp(data.get(key + "Reset"))))
    if not limits:
        raise ValueError("Missing quota")
    return limits


def capture(stream, path=CACHE):
    rates = read_json_object(stream, MAX_CLI_BYTES).get("rate_limits", {})
    clean = {}
    for key, window in (("seven_day", "weekly"), ("five_hour", "fiveHour")):
        row = rates.get(key) or {}
        used = row.get("used_percentage")
        if used is None:
            continue
        clean[window] = max(0, min(100, 100 - number(used)))
        if row.get("resets_at") is not None:
            clean[window + "Reset"] = number(row["resets_at"])
    if clean:
        store(path, clean)


def antigravity(data):
    groups = data["command"]["data"]["groups"]
    result = {AGY: [], COMBINED: []}
    has_gemini = any("gemini" in g["name"].lower() for g in groups)
    for group in groups:
        name = group["name"].lower()
        if "claude" in name:
            target = COMBINED
        elif "gemini" in name or (not has_gemini and "gpt" not in name):
            target = AGY
        else:
            continue
        for row in group["buckets"]:
            window = {"weekly": "weekly", "5h": "fiveHour", "daily": "daily"}.get(row["window"])
            if window and row.get("remaining_fraction") is not None:
                result[target].append(Limit(window, number(row["remaining_fraction"]) * 100,
                                            timestamp(row.get("reset_time"))))
    return result


def codex(proc):
    def send(message):
        proc.stdin.write(json.dumps(message).encode() + b"\n")
        proc.stdin.flush()

    send({"method": "initialize", "id": 1,
          "params": {"clientInfo": {"name": "usage_limits", "version": "1.0"}}})
    budget = MAX_CLI_BYTES
    while budget > 0:
        line = proc.stdout.readline(budget + 1)
        budget -= len(line)
        if not line or budget < 0:
            break
        reply = json.loads(line)
        if reply.get("id") == 1:
            send({"method": "initialized"})
            send({"method": "account/rateLimits/read", "id": 2,
                  "params": {"excludeResetCreditDetails": True}})
        elif reply.get("id") == 2:
            return {CODEX: codex_limits(reply["result"])}
    raise ValueError("No quota response")


def codex_limits(result):
    pools = result.get("rateLimitsByLimitId") or {"codex": result["rateLimits"]}
    limits = []
    for key, pool in pools.items():
        name = (pool.get("limitName") or key) if len(pools) > 1 else ""
        for field in ("secondary", "primary"):
            row = pool.get(field) or {}
            window = {300: "fiveHour", 10080: "weekly", 1440: "daily"}.get(row.get("windowDurationMins"))
            if window:
                limits.append(Limit(window, 100 - number(row["usedPercent"]),
                                    timestamp(row.get("resetsAt")), name))
    return limits


def executable(name):
    paths = [Path.home() / ".local/bin", Path.home() / ".cargo/bin"]
    paths += [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    for folder in paths:
        path = folder / (name + ".exe" if os.name == "nt" else name)
        if path.is_file() and os.access(path, os.X_OK):
            return path
    raise FileNotFoundError(name)


def read(name, source=None):
    if source is not None:
        return {name: feed(source)}
    if name == CLAUDE:
        return {name: feed(str(CACHE))}
    args = [executable("agy"), "usage", "--json"] if name == AGY else [executable("codex"), "app-server"]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, cwd=Path.home(),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        timer = threading.Timer(25, proc.kill)
        timer.start()
        try:
            if name == CODEX:
                return codex(proc)
            proc.stdin.close()
            return antigravity(read_json_object(proc.stdout, MAX_CLI_BYTES))
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
