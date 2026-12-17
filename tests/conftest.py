"""Las pruebas de tests/ha solo se ejecutan si está instalado Home Assistant."""
from __future__ import annotations

import importlib.util

collect_ignore = [] if importlib.util.find_spec("pytest_homeassistant_custom_component") else ["ha"]
