"""FastAPI ``Depends`` providers. Routes get services from here; tests override ``get_container``."""

from __future__ import annotations

import os
from functools import lru_cache

from fastapi import Request

from ug_agent_kill_switch.domains.models import NotAuthorized
from ug_agent_kill_switch.settings import get_settings
from ug_agent_kill_switch.wiring import Container, build


@lru_cache
def _container() -> Container:
    return build(get_settings())


def get_container() -> Container:
    return _container()


def in_databricks_apps() -> bool:
    return bool(os.environ.get("DATABRICKS_APP_NAME"))


def get_operator(request: Request) -> str:
    """The signed-in user's email, as the Databricks Apps proxy forwards it.

    The forwarded headers are only trusted inside Databricks Apps, where the proxy sets them and a
    caller cannot. Anywhere else (a laptop, a container) they are ignored and the configured
    ``KS_LOCAL_OPERATOR`` is used, so a spoofed header cannot pass the operator allow-list.
    """
    if not in_databricks_apps():
        return get_settings().local_operator
    operator = request.headers.get("x-forwarded-email") or request.headers.get("x-forwarded-preferred-username")
    if not operator:
        raise NotAuthorized("No signed-in user was forwarded by Databricks Apps.")
    return operator
