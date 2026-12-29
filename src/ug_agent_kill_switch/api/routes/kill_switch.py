"""HTTP routes. Each parses input, calls one service, serializes the result. No rules here."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from ug_agent_kill_switch.api.dependencies import get_container, get_operator
from ug_agent_kill_switch.api.schemas import (
    LEVELS,
    AgentKillIn,
    AgentOut,
    AgentPlanIn,
    PlanOut,
    RecordOut,
    ResourceKillIn,
    ResourceOut,
    ResourcePlanIn,
)
from ug_agent_kill_switch.domains.models import InvalidRequest
from ug_agent_kill_switch.settings import get_settings
from ug_agent_kill_switch.wiring import Container

router = APIRouter(prefix="/api")


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/overview")
async def overview(c: Container = Depends(get_container), operator: str = Depends(get_operator)) -> dict:
    s = get_settings()
    statuses = await run_in_threadpool(c.catalog.statuses)
    names = await run_in_threadpool(c.catalog.principal_names, statuses)
    counts: dict[str, int] = {}
    for st in statuses:
        counts[st.state] = counts.get(st.state, 0) + 1
    scopes = ["acme.ai_platform (demo)"] if c.backend == "memory" else s.scope_list
    return {"backend": c.backend, "host": c.host, "scopes": scopes, "operator": operator,
            "deny_function": c.catalog.deny_function, "levels": LEVELS, "agent_counts": counts, "agents": len(statuses),
            "principal_names": names}


@router.get("/agents", response_model=list[AgentOut])
async def agents(c: Container = Depends(get_container)) -> list[AgentOut]:
    return [AgentOut.of(s) for s in await run_in_threadpool(c.catalog.statuses)]


@router.get("/agents/{name}", response_model=AgentOut)
async def agent(name: str, c: Container = Depends(get_container)) -> AgentOut:
    return AgentOut.of(await run_in_threadpool(c.catalog.status, name, True))


@router.post("/agents/{name}/plan", response_model=PlanOut)
async def plan_agent(name: str, body: AgentPlanIn, c: Container = Depends(get_container)) -> PlanOut:
    return PlanOut.of(await run_in_threadpool(c.planner.for_agent, name, body.scope))


@router.post("/agents/{name}/kill")
async def kill_agent(name: str, body: AgentKillIn, c: Container = Depends(get_container),
                     operator: str = Depends(get_operator)) -> dict:
    if body.confirm != name:
        raise InvalidRequest(f"Type the agent name '{name}' to confirm.")
    plan = await run_in_threadpool(c.planner.for_agent, name, body.scope)  # re-plan on fresh state
    return RecordOut.of(await run_in_threadpool(c.killer.execute, plan, operator, body.reason))


@router.get("/resources", response_model=list[ResourceOut])
async def resources(c: Container = Depends(get_container)) -> list[ResourceOut]:
    res = await run_in_threadpool(c.catalog.resources)
    return [ResourceOut.of(r) for r in sorted(res.values(), key=lambda r: (r.ref.level.value, r.ref.name))]


@router.post("/resources/plan", response_model=PlanOut)
async def plan_resource(body: ResourcePlanIn, c: Container = Depends(get_container)) -> PlanOut:
    return PlanOut.of(await run_in_threadpool(c.planner.for_resource, body.ref(), body.action,
                                              tuple(body.principals)))


@router.post("/resources/kill")
async def kill_resource(body: ResourceKillIn, c: Container = Depends(get_container),
                        operator: str = Depends(get_operator)) -> dict:
    plan = await run_in_threadpool(c.planner.for_resource, body.ref(), body.action, tuple(body.principals))
    return RecordOut.of(await run_in_threadpool(c.killer.execute, plan, operator, body.reason))


@router.get("/ledger")
async def ledger(limit: int = Query(50, ge=1, le=500), c: Container = Depends(get_container)) -> list[dict]:
    return [RecordOut.of(r) for r in await run_in_threadpool(c.ledger.list, limit)]


@router.get("/ledger/{record_id}")
async def ledger_entry(record_id: str, c: Container = Depends(get_container)) -> dict:
    return RecordOut.of(await run_in_threadpool(c.ledger.get, record_id))


@router.post("/ledger/{record_id}/restore")
async def restore(record_id: str, c: Container = Depends(get_container),
                  operator: str = Depends(get_operator)) -> dict:
    return RecordOut.of(await run_in_threadpool(c.restorer.execute, record_id, operator))
