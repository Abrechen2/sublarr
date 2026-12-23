"""Studio-only presets. Credentials and destinations always belong to the provider."""

import hashlib
import json
import re
from pathlib import Path
from threading import Lock

from db.config import get_config_entry

KEY = "studio.presets.v1"
MODES = {"eco": (1, 4, 1), "standard": (4, 8, 2), "performance": (8, 16, 2)}
PROVIDERS = {"ollama", "mistral", "claude", "gemini", "openai_compat", "deepseek", "chatgpt"}


def recommended():
    try:
        cap = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        cores, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if (
            cap != "max"
            and int(cap) <= 2 * 1024**3
            or cores != "max"
            and int(cores) <= 2 * int(period)
        ):
            return "eco"
    except (OSError, ValueError):
        pass
    return "standard"


def validate(data):
    if not isinstance(data, dict) or set(data) != {"mode", "profiles"}:
        raise ValueError
    if data["mode"] not in (*MODES, "auto"):
        raise ValueError
    rows = data["profiles"]
    if not isinstance(rows, list) or len(rows) > 24:
        raise ValueError
    labels = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"label", "provider", "model"}:
            raise ValueError
        if not all(isinstance(s, str) and s.strip() == s and s.isprintable() for s in row.values()):
            raise ValueError
        if not 1 <= len(row["label"]) <= 48 or row["label"].casefold() in labels:
            raise ValueError
        labels.add(row["label"].casefold())
        if (
            row["provider"] not in PROVIDERS
            or not re.fullmatch(r"[a-zA-Z0-9][\w.:/-]{0,119}", row["model"])
            or ".." in row["model"]
        ):
            raise ValueError
    return data


def settings():
    from flask import has_app_context

    raw = get_config_entry(KEY) if has_app_context() else None
    try:
        return validate(json.loads(raw)) if raw else {"mode": "auto", "profiles": []}
    except (TypeError, ValueError):
        return {"mode": "auto", "profiles": []}


def limits(data=None):
    mode = (data or settings())["mode"]
    return MODES[recommended() if mode == "auto" else mode]


def identifier(row):
    return "profile:" + hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:24]


def resolve(name):
    if not name.startswith("profile:"):
        return name, None
    for row in settings()["profiles"]:
        if identifier(row) == name:
            return row["provider"], row["model"]
    raise ValueError("Unknown profile")


class Capacity:
    def __init__(self):
        self.lock = Lock()
        self.active = 0

    def acquire(self, blocking=False):
        maximum = limits()[2]
        with self.lock:
            if self.active >= maximum:
                return False
            self.active += 1
            return True

    def release(self):
        with self.lock:
            self.active -= 1
