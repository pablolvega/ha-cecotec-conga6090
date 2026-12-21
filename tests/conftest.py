"""Las pruebas de tests/ha solo se ejecutan si está instalado Home Assistant."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HAS_HA = importlib.util.find_spec("pytest_homeassistant_custom_component") is not None
HA_TESTS = Path(__file__).parent / "ha"

collect_ignore = [] if HAS_HA else ["ha"]


@pytest.fixture(autouse=True)
def _library_tests_may_use_sockets(request: pytest.FixtureRequest) -> None:
    """Con Home Assistant instalado, su plugin (se carga solo) bloquea la red en todas las pruebas.

    Las de la librería hablan con la nube simulada en 127.0.0.1: se les deja, como hacen las de
    tests/ha con ``socket_enabled``.
    """
    if HAS_HA and HA_TESTS not in Path(request.path).parents:
        request.getfixturevalue("socket_enabled")
