"""Programaciones del robot en el calendario de Home Assistant."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from .conga6090 import CleaningPlan

DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
# El robot no dice cuánto dura una limpieza programada: en el calendario se muestra 1 hora.
PLAN_DURATION = timedelta(hours=1)


def occurrences(plan: CleaningPlan, start: datetime, end: datetime, tz: tzinfo) -> Iterator[datetime]:
    """Inicios de ``plan`` entre ``start`` (incluido) y ``end`` (excluido), en hora local.

    Un plan sin repetición (``repeat`` = 0) solo cuenta su próxima vez desde ``start``.
    """
    if not plan.enabled or not plan.weekdays:
        return
    at = time(plan.minute_of_day // 60 % 24, plan.minute_of_day % 60)
    day: date = start.astimezone(tz).date()
    last = end.astimezone(tz).date()
    while day <= last:
        if day.weekday() in plan.weekdays:
            when = datetime.combine(day, at, tz)
            if start <= when < end:
                yield when
                if not plan.repeat:
                    return
        day += timedelta(days=1)


def next_run(plans: list[CleaningPlan] | None, now: datetime, tz: tzinfo) -> tuple[datetime, CleaningPlan] | None:
    found = [(when, p) for p in plans or [] for when in occurrences(p, now, now + timedelta(days=8), tz)]
    return min(found, key=lambda t: t[0]) if found else None


def describe(plan: CleaningPlan) -> dict[str, Any]:
    """Resumen legible de un plan, para atributos y paneles."""
    return {
        "id": plan.plan_id,
        "nombre": plan.name,
        "activo": plan.enabled,
        "repetir": plan.repeat,
        "hora": plan.time,
        "dias": [DAY_NAMES[d] for d in plan.weekdays],
        "estancias": [r.name for r in plan.rooms],
        "potencia": sorted({r.wind_power for r in plan.rooms}),
        "agua": sorted({r.water_level for r in plan.rooms}),
        "doble_pasada": [r.name for r in plan.rooms if r.twice_clean],
    }
