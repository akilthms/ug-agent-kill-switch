"""Inbound adapter: the ``ks`` CLI. Same services as the API, for runbooks and break-glass use.

    uv run ks agents                       # status of every agent
    uv run ks plan claude_code --scope AGENT
    uv run ks kill claude_code --scope AGENT --reason "leaked token" --yes
    uv run ks restore <record-id>
    uv run ks ops deploy                   # ship the app, then smoke-test every route
"""

from __future__ import annotations

import functools
import json

import typer
from rich.console import Console
from rich.table import Table

from ug_agent_kill_switch.cli.commands import ops
from ug_agent_kill_switch.domains.models import (
    ActionType,
    KillPlan,
    KillRecord,
    KillScope,
    KillSwitchError,
    ResourceRef,
)
from ug_agent_kill_switch.settings import Settings, get_settings
from ug_agent_kill_switch.wiring import Container, build

app = typer.Typer(name="ks", help="UG Agent Kill Switch: plan, kill, and restore agents on Databricks.",
                  no_args_is_help=True)
app.add_typer(ops.app, name="ops", help="Setup, deploy, and smoke-test the app.")
console = Console()

STATE_STYLE = {"LIVE": "green", "KILLED": "bold red", "DEGRADED": "yellow", "ON": "green", "OFF": "red",
               "RESTRICTED": "yellow", "ACTIVE": "bold red", "RESTORED": "green", "PARTIAL": "yellow",
               "PARTIALLY_RESTORED": "yellow", "FAILED": "red"}


def _c(backend: str | None, profile: str | None) -> Container:
    s = get_settings()
    overrides = {k: v for k, v in {"backend": backend, "profile": profile}.items() if v}
    return build(Settings(**{**s.model_dump(), **overrides}) if overrides else s)


def _operator(c: Container, given: str | None) -> str:
    """Who the ledger records. Against a workspace it is the authenticated CLI user, never a typed name,
    so the audit trail and the operator allow-list cannot be talked around."""
    if c.workspace is None:
        return given or get_settings().local_operator
    me = c.workspace.current_user.me().user_name
    if given and given.lower() != (me or "").lower():
        console.print(f"[yellow]--operator ignored: recording the authenticated user {me}.[/]")
    return me


Backend = typer.Option(None, "--backend", help="databricks or memory (offline demo estate).")
Profile = typer.Option(None, "--profile", "-p", help="Databricks CLI profile.")


def _guard(fn):
    @functools.wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except KillSwitchError as exc:
            console.print(f"[red]{type(exc).__name__}:[/] {exc}")
            raise typer.Exit(1) from exc
    return run


@app.command()
def agents(backend: str = Backend, profile: str = Profile) -> None:
    """List agents and whether each is live, killed, or degraded."""
    c = _c(backend, profile)
    t = Table("Agent", "Kind", "State", "Principals", "Resources", "Source", title="Agents")
    for s in c.catalog.statuses():
        st = STATE_STYLE.get(s.state, "white")
        t.add_row(s.agent.name, s.agent.kind.value, f"[{st}]{s.state}[/]", "\n".join(s.agent.principals) or "-",
                  str(len(s.resources)), s.agent.source)
    console.print(t)


@app.command()
def resources(backend: str = Backend, profile: str = Profile) -> None:
    """List every governed resource by kill level."""
    c = _c(backend, profile)
    t = Table("Level", "Kind", "Name", "State", "Direct grants", "Kill policies", title="Resources")
    for r in sorted(c.catalog.resources().values(), key=lambda r: (r.ref.level.value, r.ref.name)):
        state = "OFF" if r.is_off else ("RESTRICTED" if r.kill_policies else "ON")
        grants = ", ".join(sorted({f"{g.principal}:{g.privilege}" for g in r.grants if g.is_direct}))
        t.add_row(f"{r.ref.level.value} {r.ref.level.label}", r.ref.kind.value, r.ref.name,
                  f"[{STATE_STYLE.get(state, 'white')}]{state}[/]", grants or "-", ", ".join(r.kill_policies) or "-")
    console.print(t)


def _show_plan(plan: KillPlan) -> None:
    t = Table("#", "Level", "Action", "Resource", "Statement", title=f"Kill plan: {plan.agent or 'resource'}"
              + (f" ({plan.scope.value})" if plan.scope else ""), show_lines=True)
    for i, s in enumerate(plan.steps, 1):
        t.add_row(str(i), s.level.label, s.action.value + ("" if s.enforced else " (recorded only)"),
                  s.resource.name, s.statement)
    console.print(t)
    for key, others in plan.blast_radius.items():
        console.print(f"[yellow]shared:[/] {key} is also used by {', '.join(others)}")
    for w in plan.warnings:
        console.print(f"[yellow]warning:[/] {w}")


def _show_record(r: KillRecord) -> None:
    st = STATE_STYLE.get(r.status, "white")
    console.print(f"Record [bold]{r.id}[/] by {r.operator}: [{st}]{r.status}[/]")
    for o in r.outcomes:
        console.print(f"  {o.status.value:<14} {o.step.action.value:<17} {o.step.resource.key}  {o.message}")


@app.command()
@_guard
def plan(agent: str, scope: KillScope = typer.Option(KillScope.AGENT, "--scope", "-s"), backend: str = Backend,
         profile: str = Profile, as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry run: show every switch a kill would throw, with SQL/REST equivalents. Changes nothing."""
    p = _c(backend, profile).planner.for_agent(agent, scope)
    if as_json:
        from ug_agent_kill_switch.api.schemas import PlanOut

        console.print_json(PlanOut.of(p).model_dump_json())
    else:
        _show_plan(p)


@app.command()
@_guard
def kill(agent: str, reason: str = typer.Option(..., "--reason", "-r"),
         scope: KillScope = typer.Option(KillScope.AGENT, "--scope", "-s"),
         yes: bool = typer.Option(False, "--yes", help="Skip the confirmation prompt."),
         operator: str = typer.Option(None, "--operator"), backend: str = Backend, profile: str = Profile) -> None:
    """Kill an agent at the given scope."""
    c = _c(backend, profile)
    p = c.planner.for_agent(agent, scope)
    _show_plan(p)
    if p.is_empty:
        return
    if not yes:
        typer.confirm(f"Throw {len(p.steps)} switches on {agent}?", abort=True)
    _show_record(c.killer.execute(p, _operator(c, operator), reason))


@app.command("kill-resource")
@_guard
def kill_resource(resource: str = typer.Argument(..., help="KIND:name, e.g. MODEL_SERVICE:main.ai.chat"),
                  action: ActionType = typer.Option(..., "--action", "-a"),
                  principal: list[str] = typer.Option([], "--principal"),
                  reason: str = typer.Option(..., "--reason", "-r"), yes: bool = typer.Option(False, "--yes"),
                  operator: str = typer.Option(None, "--operator"), backend: str = Backend,
                  profile: str = Profile) -> None:
    """Throw one switch on one resource, at exactly one level."""
    c = _c(backend, profile)
    p = c.planner.for_resource(ResourceRef.parse(resource), action, tuple(principal))
    _show_plan(p)
    if not yes:
        typer.confirm("Proceed?", abort=True)
    _show_record(c.killer.execute(p, _operator(c, operator), reason))


@app.command()
@_guard
def restore(record_id: str, operator: str = typer.Option(None, "--operator"), backend: str = Backend,
            profile: str = Profile) -> None:
    """Reverse every switch a kill threw."""
    c = _c(backend, profile)
    _show_record(c.restorer.execute(record_id, _operator(c, operator)))


@app.command()
def ledger(limit: int = 20, backend: str = Backend, profile: str = Profile,
           as_json: bool = typer.Option(False, "--json")) -> None:
    """Show recent kills."""
    from ug_agent_kill_switch.domains.catalog import record_to_dict

    records = _c(backend, profile).ledger.list(limit)
    if as_json:
        console.print_json(json.dumps([record_to_dict(r) for r in records]))
        return
    t = Table("Id", "When (UTC)", "Operator", "Agent", "Scope", "Status", "Steps", "Reason")
    for r in records:
        t.add_row(r.id, r.created_at.strftime("%Y-%m-%d %H:%M"), r.operator, r.agent or "(resource)",
                  r.scope.value if r.scope else "-", f"[{STATE_STYLE.get(r.status, 'white')}]{r.status}[/]",
                  str(len(r.outcomes)), r.reason)
    console.print(t)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
