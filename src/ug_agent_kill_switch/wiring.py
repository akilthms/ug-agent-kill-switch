"""Composition root: build the adapter set for the chosen backend and hand services to the CLI and
API. The only module (besides adapters) that knows concrete adapter classes.
"""

from __future__ import annotations

from dataclasses import dataclass

from ug_agent_kill_switch.services.kill_switch import (
    CatalogService,
    ExecuteKillService,
    LedgerService,
    PlanKillService,
    RestoreService,
    Switchboard,
)
from ug_agent_kill_switch.settings import Settings


@dataclass
class Container:
    catalog: CatalogService
    planner: PlanKillService
    killer: ExecuteKillService
    restorer: RestoreService
    ledger: LedgerService
    backend: str
    host: str | None = None
    workspace: object | None = None  # the SDK client, for setup and smoke commands only
    fake: object | None = None  # the FakeWorkspace in memory mode, for tests


def build(settings: Settings) -> Container:
    if settings.backend == "memory":
        return _memory(settings)
    return _databricks(settings)


def _memory(settings: Settings) -> Container:
    from ug_agent_kill_switch.adapters import fakes

    ws, registry, manifest = fakes.demo_estate()
    ledger = fakes.InMemoryKillLedger()
    sw = Switchboard(fakes.InMemoryAccessControl(ws), fakes.InMemoryServiceSwitch(ws),
                     fakes.InMemoryPolicyEnforcer(ws), fakes.InMemoryAppSwitch(ws), fakes.InMemoryIdentitySwitch(ws))
    catalog = CatalogService(fakes.InMemoryInventory(ws),
                             [fakes.InMemoryAgentSource(registry), fakes.InMemoryAgentSource(manifest)],
                             ledger, "acme.ai_platform.kill_switch_deny_all")
    return Container(catalog, PlanKillService(catalog), ExecuteKillService(sw, ledger, settings.operator_set),
                     RestoreService(sw, ledger, settings.operator_set, catalog), LedgerService(ledger), "memory", fake=ws)


def _databricks(settings: Settings) -> Container:
    from databricks.sdk import WorkspaceClient

    from ug_agent_kill_switch.adapters import databricks as dbx
    from ug_agent_kill_switch.adapters.ledger import DeltaKillLedger, JsonFileKillLedger
    from ug_agent_kill_switch.adapters.manifest import YamlAgentManifest
    from ug_agent_kill_switch.clients.databricks_rest import DatabricksRest

    w = WorkspaceClient(profile=settings.profile) if settings.profile else WorkspaceClient()
    rest = DatabricksRest(w)
    ledger = (DeltaKillLedger(rest, settings.warehouse_id, settings.ledger_table) if settings.warehouse_id
              else JsonFileKillLedger(settings.ledger_file))
    sw = Switchboard(dbx.UnityCatalogAccessControl(rest), dbx.UnityGatewayServiceSwitch(rest),
                     dbx.UnityGatewayPolicyEnforcer(rest, settings.deny_function), dbx.DatabricksAppSwitch(rest),
                     dbx.ScimIdentitySwitch(rest))
    catalog = CatalogService(
        dbx.UnityGatewayInventory(rest, settings.scope_list),
        [dbx.UnityGatewayAgentRegistry(rest, settings.scope_list), YamlAgentManifest(settings.manifest)],
        ledger,
        settings.deny_function,
    )
    return Container(catalog, PlanKillService(catalog), ExecuteKillService(sw, ledger, settings.operator_set),
                     RestoreService(sw, ledger, settings.operator_set, catalog), LedgerService(ledger), "databricks",
                     host=w.config.host, workspace=w)
