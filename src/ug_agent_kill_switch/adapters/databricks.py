"""Databricks adapters: one class per port, all over the shared REST client.

Verified against a live workspace (Unity Gateway, Dec 2026):
* list Unity Gateway services in one schema with ``?parent=schemas/<catalog>.<schema>``;
* suspend/resume with ``PATCH .../<collection>/<name>?update_mask=suspended``;
* grants through ``/api/2.1/unity-catalog/permissions/<type>/<name>``, inherited grants through
  ``/effective-permissions/``; REST privilege names use underscores (``USE_CONNECTION``);
* service policies through ``/api/2.1/unity-catalog/policies`` (SQL-function policies must run in
  both phases).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

from databricks.sdk.errors import AlreadyExists, ResourceConflict
from databricks.sdk.errors import NotFound as SdkNotFound

from ug_agent_kill_switch.clients.databricks_rest import DatabricksRest
from ug_agent_kill_switch.domains.models import (
    Agent,
    AgentKind,
    Grant,
    Resource,
    ResourceKind,
    ResourceRef,
)
from ug_agent_kill_switch.domains.statements import POLICY_SECURABLE_TYPE, REST_COLLECTION
from ug_agent_kill_switch.ports.ports import (
    AccessControl,
    AgentSource,
    AppSwitch,
    IdentitySwitch,
    PolicyEnforcer,
    ResourceInventory,
    ServiceSwitch,
)

UC = "/api/2.1/unity-catalog"
PERMISSION_TYPE = {
    ResourceKind.FOUNDATION_MODEL: "model_service",
    ResourceKind.MODEL_SERVICE: "model_service",
    ResourceKind.MODEL_PROVIDER_SERVICE: "model_provider_service",
    ResourceKind.MCP_SERVICE: "mcp_service",
    ResourceKind.AGENT_SERVICE: "agent_service",
    ResourceKind.CONNECTION: "connection",
}
LIST_KEY = {
    "model-services": "model_services",
    "model-provider-services": "model_provider_services",
    "mcp-services": "mcp_services",
    "agent-services": "agent_services",
}
KIND_OF_COLLECTION = {
    "model-services": ResourceKind.MODEL_SERVICE,
    "model-provider-services": ResourceKind.MODEL_PROVIDER_SERVICE,
    "mcp-services": ResourceKind.MCP_SERVICE,
    "agent-services": ResourceKind.AGENT_SERVICE,
}
KILL_POLICY_PREFIX = "kill_switch_"


def _strip(name: str) -> str:
    """'model-services/a.b.c' -> 'a.b.c'."""
    return name.split("/", 1)[1] if "/" in name else name


def _to_domain_priv(p: str) -> str:
    return p.replace("_", " ") if p in ("USE_CONNECTION", "ALL_PRIVILEGES") else p


def _to_rest_priv(p: str) -> str:
    return p.replace(" ", "_")


def _principal_field(principal: str) -> str:
    if "@" in principal:
        return "user_name"
    if len(principal) == 36 and principal.count("-") == 4:
        return "service_principal_name"
    return "group_name"


def _kind_of_ref_name(name: str) -> ResourceKind:
    return ResourceKind.FOUNDATION_MODEL if name.startswith("system.ai.") else ResourceKind.MODEL_SERVICE


# =============================================================================== inventory


class UnityGatewayInventory(ResourceInventory):
    """Reads Unity Gateway services, connections, apps, endpoints, and principals.

    Scope is a list of ``catalog.schema`` names: every Unity Gateway service and connection in them
    is listed. Anything outside scope is still read when an agent references it (``include``), and
    dependencies are followed transitively (model service -> provider or foundation model,
    MCP or agent service -> connection). Results are cached briefly so the UI stays responsive.
    """

    def __init__(self, rest: DatabricksRest, scopes: list[str], ttl_seconds: float = 15.0) -> None:
        self._rest = rest
        self._scopes = scopes
        self._ttl = ttl_seconds
        self._cache: tuple[float, frozenset[ResourceRef], list[Resource]] | None = None
        self._lock = threading.Lock()

    def get(self, ref: ResourceRef) -> Resource | None:
        return next((r for r in self.list_resources([ref]) if r.ref == ref), None)

    def list_resources(self, include: Iterable[ResourceRef] = (), fresh: bool = False) -> list[Resource]:
        wanted = frozenset(include)
        with self._lock:
            if not fresh and self._cache and time.monotonic() - self._cache[0] < self._ttl and wanted <= self._cache[1]:
                return self._cache[2]
            resources = self._load(wanted)
            self._cache = (time.monotonic(), wanted | {r.ref for r in resources}, resources)
            return resources

    # ---------------------------------------------------------------- loading

    def _load(self, include: frozenset[ResourceRef]) -> list[Resource]:
        refs: set[ResourceRef] = set(include)
        for scope in self._scopes:
            for coll, key in LIST_KEY.items():
                for item in self._rest.paged(f"{UC}/{coll}", key, {"parent": f"schemas/{scope}"}):
                    name = _strip(item["name"])
                    kind = KIND_OF_COLLECTION[coll]
                    if coll == "model-services":
                        kind = _kind_of_ref_name(name)
                    refs.add(ResourceRef(kind, name))
            for c in self._rest.paged(f"{UC}/connections", "connections", {"parent": f"schemas/{scope}"}):
                refs.add(ResourceRef(ResourceKind.CONNECTION, c["full_name"]))
        loaded: dict[ResourceRef, Resource] = {}
        frontier = set(refs)
        with ThreadPoolExecutor(max_workers=16) as pool:
            while frontier:
                batch = [r for r in frontier if r not in loaded]
                frontier = set()
                for res in pool.map(self._load_one, batch):
                    if res is None:
                        continue
                    loaded[res.ref] = res
                    frontier.update(d for d in res.depends_on if d not in loaded)
        return sorted(loaded.values(), key=lambda r: (r.ref.level.value, r.ref.name))

    def _load_one(self, ref: ResourceRef) -> Resource | None:
        try:
            kind = ref.kind
            if kind in REST_COLLECTION:
                return self._load_service(ref)
            if kind is ResourceKind.CONNECTION:
                return self._load_connection(ref)
            if kind is ResourceKind.APP:
                return self._load_app(ref)
            if kind is ResourceKind.SERVING_ENDPOINT:
                return self._load_endpoint(ref)
            if kind is ResourceKind.SERVICE_PRINCIPAL:
                return self._load_principal(ref)
        except SdkNotFound:
            return None
        return None

    def _load_service(self, ref: ResourceRef) -> Resource | None:
        coll = REST_COLLECTION[ref.kind]
        item = self._rest.get_or_none(f"{UC}/{coll}/{DatabricksRest.q(ref.name)}")
        if item is None:
            return None
        cfg = item.get("config") or {}
        deps: list[ResourceRef] = []
        for d in (cfg.get("routing") or {}).get("destinations", []):
            if d.get("is_deleted"):
                continue
            ext = d.get("external_model_config") or {}
            if ext.get("model_provider_service"):
                deps.append(ResourceRef(ResourceKind.MODEL_PROVIDER_SERVICE, _strip(ext["model_provider_service"])))
            ppt = (d.get("pay_per_token_config") or {}).get("model")
            if ppt:
                deps.append(ResourceRef(ResourceKind.FOUNDATION_MODEL, _strip(ppt)))
        conn = (cfg.get("source_connection") or {}).get("name")
        if conn:
            deps.append(ResourceRef(ResourceKind.CONNECTION, _strip(conn)))
        return Resource(
            ref=ref,
            owner=item.get("effective_owner") or item.get("owner"),
            comment=item.get("comment"),
            suspended=bool(item.get("suspended")),
            depends_on=list(dict.fromkeys(deps)),
            grants=self._uc_grants(ref),
            kill_policies=self._kill_policies(ref),
        )

    def _load_connection(self, ref: ResourceRef) -> Resource | None:
        item = self._rest.get_or_none(f"{UC}/connections/{DatabricksRest.q(ref.name)}")
        if item is None:
            return None
        return Resource(ref=ref, owner=item.get("owner"), comment=item.get("comment"), grants=self._uc_grants(ref))

    def _uc_grants(self, ref: ResourceRef) -> list[Grant]:
        path = f"{UC}/effective-permissions/{PERMISSION_TYPE[ref.kind]}/{DatabricksRest.q(ref.name)}"
        try:
            data = self._rest.get(path)
        except Exception:  # noqa: BLE001 - grants are advisory for planning; never fail the inventory
            return []
        grants: list[Grant] = []
        for pa in data.get("privilege_assignments", []):
            for p in pa.get("privileges", []):
                src = p.get("inherited_from_name")
                grants.append(Grant(
                    principal=pa["principal"],
                    privilege=_to_domain_priv(p["privilege"]),
                    inherited_from=f"{p.get('inherited_from_type', '')} {src}".strip() if src else None,
                ))
        return grants

    def _kill_policies(self, ref: ResourceRef) -> list[str]:
        t = POLICY_SECURABLE_TYPE.get(ref.kind)
        if not t:
            return []
        try:
            data = self._rest.get(f"{UC}/policies/{t}/{DatabricksRest.q(ref.name)}")
        except Exception:  # noqa: BLE001 - service policies may not be enabled in the workspace
            return []
        return [p["name"] for p in data.get("policies", [])
                if p.get("name", "").startswith(KILL_POLICY_PREFIX)
                and p.get("on_securable_fullname") == ref.name]

    def _load_app(self, ref: ResourceRef) -> Resource | None:
        app = self._rest.get_or_none(f"/api/2.0/apps/{ref.name}")
        if app is None:
            return None
        state = (app.get("compute_status") or {}).get("state", "")
        deps: list[ResourceRef] = []
        for r in app.get("resources", []) or []:
            if r.get("serving_endpoint"):
                deps.append(ResourceRef(ResourceKind.SERVING_ENDPOINT, r["serving_endpoint"]["name"]))
            sec = r.get("uc_securable") or {}
            if sec.get("securable_full_name") and sec.get("securable_type") == "CONNECTION":
                deps.append(ResourceRef(ResourceKind.CONNECTION, sec["securable_full_name"]))
        if app.get("service_principal_client_id"):
            deps.append(ResourceRef(ResourceKind.SERVICE_PRINCIPAL, app["service_principal_client_id"]))
        return Resource(ref=ref, owner=app.get("creator"), comment=app.get("description"),
                        stopped=state in ("STOPPED", "STOPPING"), depends_on=deps,
                        grants=self._acl_grants(f"/api/2.0/permissions/apps/{ref.name}"))

    def _load_endpoint(self, ref: ResourceRef) -> Resource | None:
        ep = self._rest.get_or_none(f"/api/2.0/serving-endpoints/{ref.name}")
        if ep is None:
            return None
        return Resource(ref=ref, owner=ep.get("creator"),
                        grants=self._acl_grants(f"/api/2.0/permissions/serving-endpoints/{ep['id']}"))

    def _acl_grants(self, path: str) -> list[Grant]:
        try:
            data = self._rest.get(path)
        except Exception:  # noqa: BLE001
            return []
        grants = []
        for entry in data.get("access_control_list", []):
            who = entry.get("user_name") or entry.get("group_name") or entry.get("service_principal_name")
            for p in entry.get("all_permissions", []):
                inherited = p.get("inherited")
                grants.append(Grant(principal=who, privilege=p["permission_level"],
                                    inherited_from=",".join(p.get("inherited_from_object", [])) or "parent"
                                    if inherited else None))
        return grants

    def _load_principal(self, ref: ResourceRef) -> Resource | None:
        sp = _find_sp(self._rest, ref.name)
        if sp is None:
            return None
        return Resource(ref=ref, comment=sp.get("displayName"), disabled=not sp.get("active", True))


def _find_sp(rest: DatabricksRest, application_id: str) -> dict | None:
    data = rest.get("/api/2.0/preview/scim/v2/ServicePrincipals",
                    {"filter": f'applicationId eq "{application_id}"'})
    found = data.get("Resources", [])
    return found[0] if found else None


# =============================================================================== agent registry


class UnityGatewayAgentRegistry(AgentSource):
    """Agents registered as Unity Gateway agent services in the scoped schemas."""

    def __init__(self, rest: DatabricksRest, scopes: list[str]) -> None:
        self._rest = rest
        self._scopes = scopes

    def list_agents(self) -> list[Agent]:
        agents: list[Agent] = []
        for scope in self._scopes:
            for item in self._rest.paged(f"{UC}/agent-services", "agent_services", {"parent": f"schemas/{scope}"}):
                name = _strip(item["name"])
                agents.append(Agent(
                    name=name.split(".")[-1],
                    kind=AgentKind.REGISTERED_AGENT,
                    description=item.get("comment") or "",
                    root=ResourceRef(ResourceKind.AGENT_SERVICE, name),
                    source="registry",
                    owner_team=item.get("effective_owner") or "",
                ))
        return agents


# =============================================================================== switches


class UnityCatalogAccessControl(AccessControl):
    """UC grants for Unity Gateway services and connections; workspace ACLs for apps and endpoints."""

    def __init__(self, rest: DatabricksRest) -> None:
        self._rest = rest

    def revoke(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None:
        if ref.kind in PERMISSION_TYPE:
            self._uc_change(ref, principals, privilege, "remove")
        else:
            self._acl_remove(ref, principals, privilege)

    def grant(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None:
        if ref.kind in PERMISSION_TYPE:
            self._uc_change(ref, principals, privilege, "add")
        else:
            path = self._acl_path(ref)
            self._rest.patch(path, {"access_control_list": [
                {_principal_field(p): p, "permission_level": privilege} for p in principals]})

    def _uc_change(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str, op: str) -> None:
        path = f"{UC}/permissions/{PERMISSION_TYPE[ref.kind]}/{DatabricksRest.q(ref.name)}"
        self._rest.patch(path, {"changes": [{"principal": p, op: [_to_rest_priv(privilege)]} for p in principals]})

    def _acl_path(self, ref: ResourceRef) -> str:
        if ref.kind is ResourceKind.APP:
            return f"/api/2.0/permissions/apps/{ref.name}"
        ep = self._rest.get(f"/api/2.0/serving-endpoints/{ref.name}")
        return f"/api/2.0/permissions/serving-endpoints/{ep['id']}"

    def _acl_remove(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None:
        """Workspace ACLs have no 'remove' verb: rewrite the direct ACL without these entries."""
        path = self._acl_path(ref)
        current = self._rest.get(path)
        keep = []
        for entry in current.get("access_control_list", []):
            field = next((f for f in ("user_name", "group_name", "service_principal_name") if entry.get(f)), None)
            if not field:
                continue
            who = entry[field]
            for p in entry.get("all_permissions", []):
                if p.get("inherited"):
                    continue
                if who in principals and p["permission_level"] == privilege:
                    continue
                keep.append({field: who, "permission_level": p["permission_level"]})
        self._rest.put(path, {"access_control_list": keep})


class UnityGatewayServiceSwitch(ServiceSwitch):
    def __init__(self, rest: DatabricksRest) -> None:
        self._rest = rest

    def _set(self, ref: ResourceRef, value: bool) -> None:
        coll = REST_COLLECTION[ref.kind]
        self._rest.patch(f"{UC}/{coll}/{DatabricksRest.q(ref.name)}", {"suspended": value},
                         query={"update_mask": "suspended"})

    def suspend(self, ref: ResourceRef) -> None:
        self._set(ref, True)

    def resume(self, ref: ResourceRef) -> None:
        self._set(ref, False)


class UnityGatewayPolicyEnforcer(PolicyEnforcer):
    """Attaches the deny-all SQL function as an ENFORCE service policy at rank 1 (evaluated first)."""

    def __init__(self, rest: DatabricksRest, deny_function: str) -> None:
        self._rest = rest
        self._fn = deny_function

    def attach_deny(self, ref: ResourceRef, policy_name: str, principals: tuple[str, ...]) -> None:
        t = POLICY_SECURABLE_TYPE[ref.kind]
        body = {
            "name": policy_name,
            "comment": "Created by the agent kill switch. Restore the kill to remove it.",
            "on_securable_type": t,
            "on_securable_fullname": ref.name,
            "for_securable_type": t,
            "policy_type": "POLICY_TYPE_SERVICE",
            "to_principals": list(principals),
            "service": {
                "custom": {"sql_function": {"function_name": f"functions/{self._fn}"}},
                "phases": ["PRE_CALL", "POST_CALL"],
                "mode": "ENFORCE",
                "rank": 1,
            },
        }
        try:
            self._rest.post(f"{UC}/policies", body)
        except (AlreadyExists, ResourceConflict):
            pass  # already killed: the same deterministic policy is in place

    def drop(self, ref: ResourceRef, policy_name: str) -> None:
        t = POLICY_SECURABLE_TYPE[ref.kind]
        try:
            self._rest.delete(f"{UC}/policies/{t}/{DatabricksRest.q(ref.name)}/{policy_name}")
        except SdkNotFound:
            pass


class DatabricksAppSwitch(AppSwitch):
    def __init__(self, rest: DatabricksRest) -> None:
        self._rest = rest

    def stop(self, name: str) -> None:
        self._rest.post(f"/api/2.0/apps/{name}/stop")

    def start(self, name: str) -> None:
        self._rest.post(f"/api/2.0/apps/{name}/start")


class ScimIdentitySwitch(IdentitySwitch):
    """Deactivates a service principal in the workspace (SCIM ``active=false``)."""

    def __init__(self, rest: DatabricksRest) -> None:
        self._rest = rest

    def _set(self, application_id: str, active: bool) -> None:
        sp = _find_sp(self._rest, application_id)
        if sp is None:
            raise SdkNotFound(f"Service principal {application_id} not found")
        # Raw call on purpose: the SDK's typed patch drops ``value: false`` and the API rejects it.
        try:
            self._rest.patch(f"/api/2.0/preview/scim/v2/ServicePrincipals/{sp['id']}", {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                "Operations": [{"op": "replace", "path": "active", "value": active}],
            })
        except Exception as exc:
            if "unable to parse response" in str(exc):
                raise PermissionError(
                    f"Could not set active={active} on service principal {application_id}. Changing a "
                    "principal's active state needs workspace admin for the kill switch identity.") from exc
            raise

    def disable(self, application_id: str) -> None:
        self._set(application_id, False)

    def enable(self, application_id: str) -> None:
        self._set(application_id, True)
