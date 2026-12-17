"""Calendario con las programaciones guardadas en el robot (solo lectura)."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .conga6090 import CleaningPlan
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity
from .plans import PLAN_DURATION, describe, next_run, occurrences


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaPlansCalendar(entry.runtime_data)])


def _event(when: datetime, plan: CleaningPlan) -> CalendarEvent:
    info = describe(plan)
    rooms = ", ".join(info["estancias"]) or "todas las estancias"
    return CalendarEvent(start=when, end=when + PLAN_DURATION, summary=f"{plan.name}: {rooms}",
                         description=f"Programación del robot. Estancias: {rooms}.", uid=f"{plan.plan_id}-{when:%Y%m%d}")


class CongaPlansCalendar(CongaEntity, CalendarEntity):
    _attr_translation_key = "plans"

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "plans_calendar")

    @property
    def available(self) -> bool:
        return self.coordinator.data.plans is not None

    @property
    def event(self) -> CalendarEvent | None:
        found = next_run(self.coordinator.data.plans, dt_util.now(), dt_util.get_default_time_zone())
        return _event(*found) if found else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime,
                               end_date: datetime) -> list[CalendarEvent]:
        tz = dt_util.get_default_time_zone()
        events = [_event(when, plan) for plan in self.coordinator.data.plans or []
                  for when in occurrences(plan, start_date, end_date, tz)]
        return sorted(events, key=lambda e: e.start)
