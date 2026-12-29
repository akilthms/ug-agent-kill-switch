"""Agent manifest: a YAML file declaring what the Unity Gateway registry cannot model.

Coding agents and apps are not agent services, and registered agents do not declare which model
or MCP services they call or which principals they run as. The manifest fills those gaps.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ug_agent_kill_switch.domains.models import Agent, AgentKind, InvalidRequest, ResourceRef
from ug_agent_kill_switch.ports.ports import AgentSource


class YamlAgentManifest(AgentSource):
    def __init__(self, path: Path) -> None:
        self._path = path

    def list_agents(self) -> list[Agent]:
        if not self._path.exists():
            return []
        data = yaml.safe_load(self._path.read_text()) or {}
        agents = []
        for i, entry in enumerate(data.get("agents", [])):
            try:
                agents.append(Agent(
                    name=entry["name"],
                    kind=AgentKind(entry.get("kind", "REGISTERED_AGENT")),
                    description=entry.get("description", ""),
                    root=ResourceRef.parse(entry["root"]) if entry.get("root") else None,
                    principals=[str(p) for p in entry.get("principals", [])],
                    resources=[ResourceRef.parse(r) for r in entry.get("resources", [])],
                    source="manifest",
                    owner_team=entry.get("owner_team", ""),
                ))
            except (KeyError, ValueError) as exc:
                raise InvalidRequest(f"{self._path} agents[{i}] is invalid: {exc}") from exc
        return agents
