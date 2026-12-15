"""Setup de l'intégration ha_pc_remote."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONF_AREA, DOMAIN, PLATFORMS
from .coordinator import PcRemoteData

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Configure une entrée (un PC)."""
    pc_data = PcRemoteData(hass, entry)
    entry.runtime_data = pc_data

    # Crée l'appareil tout de suite (avant les entités) pour pouvoir y
    # appliquer l'Area choisie à la configuration. Les entités réclament
    # le même identifiant : elles fusionnent dans cet appareil.
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="ha-infra",
        model="PC Linux",
    )
    area_id = (entry.options or {}).get(CONF_AREA) or entry.data.get(CONF_AREA)
    if area_id and device.area_id != area_id:
        dev_reg.async_update_device(device.id, area_id=area_id)
    # Un reconfigure qui change le nom met à jour l'appareil (si l'utilisateur
    # ne l'a pas renommé manuellement via name_by_user, prioritaire dans l'UI).
    if entry.title and device.name != entry.title and not device.name_by_user:
        dev_reg.async_update_device(device.id, name=entry.title)

    await pc_data.coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Recharge l'entrée quand les options changent."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Décharge une entrée."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
