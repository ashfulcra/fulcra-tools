"""Configuration. Generic code; every value that names a person, account,
channel or command lives in a HOST-LOCAL JSON file, never in the repo.

Lookup order for the file: `--config PATH`, `$FULCRA_SWITCHBOARD_CONFIG`,
`./.fulcra-switchboard.json`, `~/.config/fulcra-switchboard/config.json`.
`$FULCRA_SWITCHBOARD_AGENT` overrides `agent` (one host can run several
sessions, each with its own identity).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

DEFAULTS = {
    "overlap_minutes": 30,
    "bootstrap_lookback_days": 14,
    "heartbeat_minutes": 15,
    "stale_minutes": 30,
    "poll_seconds": 300,
    "daily_notify_cap": 6,
    "retention_days": 30,
    "readback_cycles": 3,
    "accept_minutes": 120,
    "daily_wake_budget": 24,
}


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    workspace: str
    channel: str                       # "MomentAnnotation/<uuid>"
    front_door: str                    # agent name that owns the operator surface
    switchboard: str = "switchboard"   # the daemon's member name
    switchboard_role: str = "switchboard"
    agent: str = ""                    # identity of the agent running this command
    operator: str = "operator"         # how the operator is named in rendered text
    state_path: str = ""               # store path of the published state file
    routing_path: str = ""             # store path of routing.md
    expected_agents: list = field(default_factory=list)
    wake_routes: dict = field(default_factory=dict)   # name -> {"argv": [...]}
    agents: dict = field(default_factory=dict)        # agent -> {"wake": name, "sponsor": name}
    notify: dict = field(default_factory=dict)        # {"argv": [...]} fed the digest on stdin
    state_dir: str = ""
    settings: dict = field(default_factory=dict)

    def setting(self, key: str):
        return self.settings.get(key, DEFAULTS[key])

    @property
    def workspace_root(self) -> str:
        return f"workspace/{self.workspace}"

    @property
    def resolved_state_path(self) -> str:
        return self.state_path or f"{self.workspace_root}/role/{self.switchboard_role}/progress.md"

    @property
    def resolved_routing_path(self) -> str:
        return self.routing_path or f"{self.workspace_root}/routing.md"

    @property
    def local_dir(self) -> Path:
        base = self.state_dir or os.environ.get("FULCRA_SWITCHBOARD_STATE_DIR") \
            or os.path.join(os.path.expanduser("~"), ".local", "state", "fulcra-switchboard")
        return Path(base) / self.workspace


def find_config_path(explicit: Optional[str] = None) -> Optional[Path]:
    for candidate in (explicit, os.environ.get("FULCRA_SWITCHBOARD_CONFIG"),
                      ".fulcra-switchboard.json",
                      os.path.join(os.path.expanduser("~"), ".config",
                                   "fulcra-switchboard", "config.json")):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def load(explicit: Optional[str] = None) -> Config:
    path = find_config_path(explicit)
    if path is None:
        raise ConfigError("no switchboard config found (see the package README)")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"unreadable config {path}: {exc}") from exc
    return from_dict(raw)


def from_dict(raw: dict) -> Config:
    if not isinstance(raw, dict):
        raise ConfigError("config must be a JSON object")
    missing = [k for k in ("workspace", "channel", "front_door") if not raw.get(k)]
    if missing:
        raise ConfigError(f"config is missing {', '.join(missing)}")
    if not str(raw["channel"]).startswith("MomentAnnotation/"):
        raise ConfigError("channel must be an exact MomentAnnotation/<uuid>")
    settings = {k: raw[k] for k in DEFAULTS if k in raw}
    known = {f for f in Config.__dataclass_fields__ if f != "settings"}
    cfg = Config(**{k: v for k, v in raw.items() if k in known}, settings=settings)
    env_agent = os.environ.get("FULCRA_SWITCHBOARD_AGENT")
    if env_agent:
        cfg.agent = env_agent
    return cfg
