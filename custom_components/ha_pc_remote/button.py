"""Boutons : Wake-on-LAN et Shutdown SSH."""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import PcRemoteData
from .pc import send_wol, shutdown

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    pc: PcRemoteData = entry.runtime_data
    async_add_entities([PcWakeButton(pc), PcShutdownButton(pc)])


class PcButtonBase(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, pc: PcRemoteData, key: str, name: str, icon: str) -> None:
        self._pc = pc
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{pc.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pc.entry.entry_id)},
            name=pc.entry.title,
            manufacturer="ha-infra",
            model="PC Linux",
        )


class PcWakeButton(PcButtonBase):
    """Envoie un magic packet Wake-on-LAN."""

    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "wake", "Allumer (WOL)", "mdi:power")

    async def async_press(self) -> None:
        _LOGGER.info("WOL envoyé pour %s (%s)", self._pc.host, self._pc.mac)
        await send_wol(self._pc.mac, host_hint=self._pc.host)
        # Déclenche un sondage immédiat pour détecter l'allumage plus vite
        self.hass.async_create_task(self._pc.coordinator.async_request_refresh())

    @property
    def available(self) -> bool:
        # Le WOL n'a de sens que si le PC est éteint, mais on le laisse
        # utilisable dans les deux cas (sécurité : redemande une allumette).
        return True


class PcShutdownButton(PcButtonBase):
    """Éteint le PC via SSH (compte restreint ha-ctl)."""

    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "shutdown", "Éteindre (SSH)", "mdi:power-off")

    async def async_press(self) -> None:
        _LOGGER.info("Shutdown demandé pour %s", self._pc.host)
        await shutdown(
            self._pc.host,
            self._pc.ssh_port,
            self._pc.ssh_user,
            self._pc.ssh_key,
        )
        self.hass.async_create_task(self._pc.coordinator.async_request_refresh())

    @property
    def available(self) -> bool:
        # Utile seulement si le PC est allumé
        data = self._pc.coordinator.data
        return bool(data and data.get("online"))
