"""Pruebas de la integración: necesitan pytest-homeassistant-custom-component (Python 3.14)."""
from __future__ import annotations

import pytest

# El plugin pytest_homeassistant_custom_component se carga solo al estar instalado (entry point
# «homeassistant»); pytest ya no acepta pytest_plugins en un conftest que no esté arriba del todo.


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):  # noqa: ANN001
    yield


if __import__("sys").platform == "win32":
    # Home Assistant no soporta Windows: allí el bucle asyncio usa sockets TCP internos,
    # que el bloqueo de red de las pruebas de HA impide. Solo para ejecutar las pruebas en Windows;
    # la resolución DNS sigue bloqueada, así que las pruebas no pueden salir a Internet.
    import pytest_socket

    pytest_socket.disable_socket = lambda *args, **kwargs: None
