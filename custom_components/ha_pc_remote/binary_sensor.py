"""Binary sensor : état online/offline du PC (sonde TCP)."""
from __future__ import annotations

from datetime import datetime, timezone
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PcRemoteData


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    pc_data: PcRemoteData = entry.runtime_data
    async_add_entities([PcOnlineSensor(pc_data)])


class PcOnlineSensor(CoordinatorEntity, BinarySensorEntity):
    """True si le PC répond à la sonde TCP (donc allumé et joignable)."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True
    _attr_name = "En ligne"

    def __init__(self, pc_data: PcRemoteData) -> None:
        super().__init__(pc_data.coordinator)
        self._pc = pc_data
        self._attr_unique_id = f"{pc_data.entry.entry_id}_online"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pc_data.entry.entry_id)},
            name=pc_data.entry.title,
            manufacturer="ha-infra",
            model="PC Linux",
            configuration_url=f"ssh://{pc_data.ssh_user}@{pc_data.host}:{pc_data.ssh_port}",
        )

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if not data:
            return None
        return bool(data.get("online"))

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data or {}
        status = data.get("status") or {}
        attrs = {
            "host": self._pc.host,
            "mac": self._pc.mac,
            # Nom de l'appareil : la carte dashboard « une seule ligne »
            # dérive le nom affiché depuis cette entité.
            "device_name": self._pc.entry.title,
        }
        updated = data.get("updated")
        if updated:
            attrs["last_update"] = datetime.fromtimestamp(
                updated, tz=timezone.utc
            ).isoformat()
        if status.get("hostname"):
            attrs["hostname"] = status["hostname"]
        if data.get("error"):
            attrs["error"] = data["error"]
        return attrs
