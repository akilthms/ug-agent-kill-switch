"""Shared fixtures. Tests run on the in-memory adapters; no workspace needed."""

import pytest

from ug_agent_kill_switch.settings import Settings
from ug_agent_kill_switch.wiring import Container, build


@pytest.fixture
def container() -> Container:
    return build(Settings(backend="memory", operators=""))
