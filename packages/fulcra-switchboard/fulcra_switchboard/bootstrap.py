"""Render the bootstrap prompt the operator pastes into an agent.

Three variants: same-account (shell or harness with the Fulcra CLI),
sponsored (an agent on another Fulcra account, reached through a sponsor on
the main account), chat-app (MCP connector only, mailbox wake).
"""
from __future__ import annotations

from importlib import resources
from string import Template

from .config import Config

VARIANTS = ("same-account", "sponsored", "chat-app")


class BootstrapError(ValueError):
    pass


def render(cfg: Config, agent: str, variant: str, sponsor: str = "") -> str:
    if variant not in VARIANTS:
        raise BootstrapError(f"variant must be one of {', '.join(VARIANTS)}")
    if not agent:
        raise BootstrapError("an agent name is required")
    if variant == "sponsored" and not (sponsor or cfg.agents.get(agent, {}).get("sponsor")):
        raise BootstrapError("a sponsored agent needs --sponsor (a main-account member)")
    text = resources.files("fulcra_switchboard").joinpath(
        f"templates/bootstrap-{variant}.md").read_text(encoding="utf-8")
    return Template(text).substitute(
        agent=agent, workspace=cfg.workspace, workspace_root=cfg.workspace_root,
        channel=cfg.channel, operator=cfg.operator, switchboard=cfg.switchboard,
        state_path=cfg.resolved_state_path,
        stale_minutes=cfg.setting("stale_minutes"),
        sponsor=sponsor or cfg.agents.get(agent, {}).get("sponsor", ""))
