"""Coordinator : sondage périodique (TCP + SSH status) par PC."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    ATTR_BATTERY,
    CONF_HOST,
    CONF_MAC,
    CONF_POWER_SENSOR,
    CONF_SCAN_INTERVAL,
    CONF_SSH_KEY,
    CONF_SSH_PORT,
    CONF_SSH_USER,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .pc import SSHError, get_status, tcp_probe

_LOGGER = logging.getLogger(__name__)


class PcRemoteData:
    """Données runtime d'une entrée de configuration."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        # Les options (flow Options) priment sur la configuration initiale
        data = {**entry.data, **entry.options}
        self.host: str = data[CONF_HOST]
        self.mac: str = data[CONF_MAC]
        self.ssh_user: str = data[CONF_SSH_USER]
        # int() : tolère un port stocké en float (ex. 22.0) — sinon
        # configuration_url (yarl) rejette ':22.0' et l'ajout d'entité échoue.
        self.ssh_port: int = int(data[CONF_SSH_PORT])
        self.ssh_key: str = hass.config.path(data[CONF_SSH_KEY])
        self.power_sensor: str | None = data.get(CONF_POWER_SENSOR)

        interval = data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        self.coordinator = PcRemoteCoordinator(hass, self, interval)

        # Puissance externe (prise connectée) mise à jour par listener
        self.external_power: float | None = None
        if self.power_sensor:
            # async_track_state_change_event : routage efficace par entity_id
            # (l'ancien bus.async_listen_exact n'existe pas dans HA 2026.12)
            entry.async_on_unload(
                async_track_state_change_event(
                    hass,
                    self.power_sensor,
                    self._handle_power_state,
                )
            )
            state = hass.states.get(self.power_sensor)
            if state and state.state not in ("unknown", "unavailable"):
                try:
                    self.external_power = float(state.state)
                except ValueError:
                    pass

    def _handle_power_state(self, event: Any) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state in ("unknown", "unavailable"):
            self.external_power = None
            return
        try:
            self.external_power = float(new_state.state)
        except (ValueError, TypeError):
            self.external_power = None

    @property
    def power_watts(self) -> float | None:
        """Puissance : prise connectée si configurée, sinon batterie ACPI."""
        if self.external_power is not None:
            return self.external_power
        status = self.coordinator.data or {}
        battery = status.get(ATTR_BATTERY)
        if battery and "watts" in battery:
            return battery["watts"]
        return None


class PcRemoteCoordinator(DataUpdateCoordinator[dict]):
    """Sondage : probe TCP puis métriques SSH si la machine répond."""

    def __init__(
        self, hass: HomeAssistant, pc_data: PcRemoteData, interval: int
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=pc_data.entry,
            name=f"{DOMAIN}_{pc_data.entry.entry_id}",
            update_interval=timedelta(seconds=interval),
        )
        self.pc_data = pc_data

    async def _async_update_data(self) -> dict:
        host = self.pc_data.host
        port = self.pc_data.ssh_port

        online = await tcp_probe(host, port)
        result: dict[str, Any] = {
            "online": online,
            "status": None,
            "error": None,
            "updated": time.time(),
        }

        if online:
            try:
                status = await get_status(
                    host,
                    port,
                    self.pc_data.ssh_user,
                    self.pc_data.ssh_key,
                )
                result["status"] = status
            except SSHError as err:
                result["error"] = str(err)
                _LOGGER.warning("PC %s : %s", host, err)
            except Exception as err:  # noqa: BLE001
                result["error"] = f"Erreur inattendue : {err}"
                _LOGGER.exception("PC %s : erreur inattendue", host)

        return result
