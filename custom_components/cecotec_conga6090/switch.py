"""Un interruptor por programación del robot: activarla o desactivarla."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import CleaningPlan, CongaError
from .const import DOMAIN
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity
from .plans import describe


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def sync_plans() -> None:
        plans = coordinator.data.plans
        if plans is None:
            return
        current = {p.plan_id for p in plans}
        new = current - known
        if new:
            known.update(new)
            async_add_entities(CongaPlanSwitch(coordinator, pid) for pid in sorted(new))
        # Las programaciones borradas (aquí o en la app) desaparecen también de HA.
        registry = er.async_get(hass)
        for pid in known - current:
            known.discard(pid)
            entity_id = registry.async_get_entity_id(
                "switch", DOMAIN, f"{coordinator.robot_id}_{plan_key(pid)}")
            if entity_id:
                registry.async_remove(entity_id)

    sync_plans()
    entry.async_on_unload(coordinator.async_add_listener(sync_plans))


def plan_key(plan_id: int) -> str:
    return f"plan_{plan_id}"


class CongaPlanSwitch(CongaEntity, SwitchEntity):
    _attr_translation_key = "plan"

    def __init__(self, coordinator: CongaCoordinator, plan_id: int) -> None:
        super().__init__(coordinator, plan_key(plan_id))
        self._plan_id = plan_id
        plan = self._plan
        self._attr_translation_placeholders = {"plan": plan.name if plan else str(plan_id)}

    @property
    def _plan(self) -> CleaningPlan | None:
        return next((p for p in self.coordinator.data.plans or [] if p.plan_id == self._plan_id), None)

    @property
    def available(self) -> bool:
        return self._plan is not None

    @property
    def is_on(self) -> bool | None:
        plan = self._plan
        return plan.enabled if plan else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plan = self._plan
        return describe(plan) if plan else {"id": self._plan_id}

    async def _set(self, enabled: bool) -> None:
        c = self.coordinator
        try:
            await c.async_plans_action(c.client.set_plan_enabled(c.robot_id, self._plan_id, enabled))
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo cambiar la programación: {err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
