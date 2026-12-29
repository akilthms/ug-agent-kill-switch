"""Configuration, from environment variables and an optional .env file (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="KS_", extra="ignore")

    # "databricks" talks to the workspace; "memory" runs on the built-in demo estate, offline.
    backend: str = "databricks"
    # Databricks CLI profile for local runs. Ignored inside Databricks Apps (it injects credentials).
    profile: str | None = None
    # Schemas whose Unity Gateway services and connections the switch governs (comma-separated).
    scopes: str = "main.agent_kill_switch"
    # Agent manifest: coding agents, apps, and the principals and dependencies of registered agents.
    # A gitignored assets/agents.local.yaml, when present, wins over the committed sample.
    manifest: Path = (PROJECT_ROOT / "assets" / "agents.local.yaml"
                      if (PROJECT_ROOT / "assets" / "agents.local.yaml").exists()
                      else PROJECT_ROOT / "assets" / "agents.yaml")
    # The deny-all SQL function attached as a service policy. Create it once: `ks ops setup`.
    # Empty: <first scope>.kill_switch_deny_all.
    deny_function: str = ""
    # Ledger: a Delta table when a warehouse is set (deployed app), else a local JSON file.
    warehouse_id: str | None = None
    # Empty: <first scope>.kill_switch_ledger.
    ledger_table: str = ""
    ledger_file: Path = PROJECT_ROOT / ".kill_switch" / "ledger.json"
    # Comma-separated operator emails allowed to kill and restore. Empty: anyone the app admits.
    operators: str = ""
    # Local operator identity for the CLI and for local runs of the API.
    local_operator: str = "local-operator"

    def model_post_init(self, _context: object) -> None:
        home = self.scope_list[0] if self.scope_list else "main.agent_kill_switch"
        self.deny_function = self.deny_function or f"{home}.kill_switch_deny_all"
        self.ledger_table = self.ledger_table or f"{home}.kill_switch_ledger"

    @property
    def scope_list(self) -> list[str]:
        return [s.strip() for s in self.scopes.split(",") if s.strip()]

    @property
    def operator_set(self) -> frozenset[str]:
        return frozenset(o.strip().lower() for o in self.operators.split(",") if o.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
