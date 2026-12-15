"""Formulaire de configuration (UI) de ha_pc_remote."""
from __future__ import annotations

import os
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AREA,
    CONF_HOST,
    CONF_MAC,
    CONF_NAME,
    CONF_POWER_SENSOR,
    CONF_SCAN_INTERVAL,
    CONF_SSH_KEY,
    CONF_SSH_PORT,
    CONF_SSH_USER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SSH_PORT,
    DEFAULT_SSH_USER,
    DOMAIN,
)


def _normalize_mac(mac: str) -> str | None:
    """Retourne la MAC en minuscules sans séparateurs, ou None si invalide.

    Accepte AA:BB:CC:DD:EE:FF, aa-bb-..., aabb.ccdd.eeff... — la forme
    normalisée sert d'identité (unique_id) : deux entrées pour le même PC
    sont refusées même si l'IP change (DHCP) ou la casse/separateurs diffèrent.
    """
    cleaned = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(cleaned) != 12:
        return None
    return cleaned.lower()


def _base_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    # Ne poser un défaut que s'il est non vide : probatio VALIDE la valeur
    # par défaut, et EntitySelector(None) lève
    # "Entity None is neither a valid entity ID nor a valid UUID".
    power_default = defaults.get(CONF_POWER_SENSOR)
    power_marker = (
        vol.Optional(CONF_POWER_SENSOR, default=power_default)
        if power_default
        else vol.Optional(CONF_POWER_SENSOR)
    )
    # Même règle pour l'Area : pas de défaut si vide.
    area_default = defaults.get(CONF_AREA)
    area_marker = (
        vol.Optional(CONF_AREA, default=area_default)
        if area_default
        else vol.Optional(CONF_AREA)
    )
    return vol.Schema(
        {
            vol.Optional(
                CONF_NAME, default=defaults.get(CONF_NAME, "")
            ): selector.TextSelector(),
            area_marker: selector.AreaSelector(),
            vol.Required(
                CONF_HOST, default=defaults.get(CONF_HOST, "")
            ): selector.TextSelector(),
            vol.Required(
                CONF_MAC, default=defaults.get(CONF_MAC, "")
            ): selector.TextSelector(),
            vol.Optional(
                CONF_SSH_USER, default=defaults.get(CONF_SSH_USER, DEFAULT_SSH_USER)
            ): selector.TextSelector(),
            vol.Optional(
                CONF_SSH_PORT, default=defaults.get(CONF_SSH_PORT, DEFAULT_SSH_PORT)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_SSH_KEY, default=defaults.get(CONF_SSH_KEY, "")
            ): selector.TextSelector(),
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30, max=3600, step=30, unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            power_marker: selector.EntitySelector(
                # Pas de filtre device_class : la prise connectée / le capteur
                # de template peuvent ne pas être classés "power".
                selector.EntitySelectorConfig(domain=["sensor"])
            ),
        }
    )


class PcRemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Flow de configuration initial : un PC par entrée."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            mac = user_input[CONF_MAC].strip()
            key = user_input[CONF_SSH_KEY].strip()
            mac_norm = _normalize_mac(mac)

            if mac_norm is None:
                errors[CONF_MAC] = "invalid_mac"
            elif not os.path.isfile(self.hass.config.path(key)):
                errors[CONF_SSH_KEY] = "key_not_found"
            else:
                # Une entrée par PC : identité = adresse MAC normalisée
                # (l'IP peut changer via DHCP, la MAC non).
                await self.async_set_unique_id(mac_norm)
                self._abort_if_unique_id_configured()
                title = (user_input.get(CONF_NAME) or "").strip() or host
                return self.async_create_entry(
                    title=title,
                    data={**user_input, CONF_MAC: mac_norm},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_base_schema(user_input),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict | None = None):
        """Permet de modifier IP/MAC/clé/nom d'une entrée existante."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()

        if user_input is not None:
            mac = user_input[CONF_MAC].strip()
            key = user_input[CONF_SSH_KEY].strip()
            mac_norm = _normalize_mac(mac)
            if mac_norm is None:
                errors[CONF_MAC] = "invalid_mac"
            elif not os.path.isfile(self.hass.config.path(key)):
                errors[CONF_SSH_KEY] = "key_not_found"
            else:
                # Le titre suit le nom : c'est lui qui donne son nom à
                # l'appareil (et donc le slug des entités).
                title = (user_input.get(CONF_NAME) or "").strip() or entry.title
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, **user_input, CONF_MAC: mac_norm},
                    title=title,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_base_schema({**entry.data, **entry.options}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PcRemoteOptionsFlow(config_entry)


class PcRemoteOptionsFlow(OptionsFlow):
    """Options : intervalle de scan + capteur de puissance (prise)."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input: dict | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self._entry.data, **self._entry.options}
        power_default = current.get(CONF_POWER_SENSOR)
        power_marker = (
            vol.Optional(CONF_POWER_SENSOR, default=power_default)
            if power_default
            else vol.Optional(CONF_POWER_SENSOR)
        )
        area_default = current.get(CONF_AREA)
        area_marker = (
            vol.Optional(CONF_AREA, default=area_default)
            if area_default
            else vol.Optional(CONF_AREA)
        )
        schema = vol.Schema(
            {
                area_marker: selector.AreaSelector(),
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=30, max=3600, step=30, unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                power_marker: selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["sensor"])
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
