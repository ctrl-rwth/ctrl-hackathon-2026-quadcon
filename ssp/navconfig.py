"""Settings of the navigation stack: one file, config/nav.yaml.

    cfg = navconfig.load()                                   # config/nav.yaml of this repo, or load("other.yaml")
    spec = cfg["localisation"]["start_pose"]
    follower = navconfig.section(cfg, "follower", FollowerConfig)      # a dataclass filled from one section

Every module keeps its defaults in a dataclass, next to the code that uses them and with the
reason for each number. The file holds only what differs per robot or per site. A key that the
dataclass does not have is an error and is not ignored: a mistyped name must not leave a
default in force without anybody noticing.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "nav.yaml"


def load(path: str | Path | None = None) -> dict:
    """The file as a dictionary of sections. A missing or malformed file is an error that names it."""
    import yaml
    path = Path(path) if path is not None else DEFAULT_PATH
    if not path.is_file():
        raise FileNotFoundError(f"navigation settings not found: {path}")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or not all(isinstance(v, dict) or v is None for v in cfg.values()):
        raise ValueError(f"{path}: expected sections (localisation:, planner:, ...) each holding keys")
    return {k: (v or {}) for k, v in cfg.items()}


def section(cfg: dict, name: str, cls):
    """One section of the file as an instance of the dataclass `cls`; keys that are absent keep
    the dataclass's defaults, keys that `cls` does not have raise."""
    values = dict(cfg.get(name) or {})
    known = [f.name for f in dataclasses.fields(cls)]
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ValueError(f"config section '{name}': unknown key(s) {', '.join(unknown)}; it has: {', '.join(known)}")
    return cls(**values)
