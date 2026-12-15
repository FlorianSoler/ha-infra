"""Capteurs : état, CPU, RAM, disque, GPU, puissance."""
from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_BATTERY,
    ATTR_CPU,
    ATTR_DISK,
    ATTR_GPU,
    ATTR_MEMORY,
    DOMAIN,
)
from .coordinator import PcRemoteData


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    pc: PcRemoteData = entry.runtime_data
    entities: list[SensorEntity] = [
        PcStateSensor(pc),
        PcCpuSensor(pc),
        PcRamSensor(pc),
        PcDiskSensor(pc),
        PcGpuSensor(pc),
        PcPowerSensor(pc),
    ]
    async_add_entities(entities)


class PcSensorBase(CoordinatorEntity, SensorEntity):
    """Base commune : disponibilité liée à l'état online + status présent."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, pc: PcRemoteData, key: str, name: str, icon: str) -> None:
        super().__init__(pc.coordinator)
        self._pc = pc
        self._key = key
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{pc.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pc.entry.entry_id)},
            name=pc.entry.title,
            manufacturer="ha-infra",
            model="PC Linux",
        )

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        return bool(data and data.get("online") and data.get("status"))

    @property
    def status(self) -> dict:
        return (self.coordinator.data or {}).get("status") or {}


_STATE_ICONS = {
    "allume": "mdi:desktop-tower",
    "eteint": "mdi:power-standby",
    "inconnu": "mdi:help-circle",
}


class PcStateSensor(CoordinatorEntity, SensorEntity):
    """Indicateur d'état textuel : allumé / éteint / inconnu.

    Contrairement aux capteurs de métriques, il reste disponible même PC
    hors ligne — c'est lui qui indique l'état. Utile pour les automations,
    les templates et la voix (« éteins le PC bureau » via un état lisible).
    """

    _attr_has_entity_name = True

    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc.coordinator)
        self._pc = pc
        self._attr_name = "État"
        self._attr_unique_id = f"{pc.entry.entry_id}_etat"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pc.entry.entry_id)},
            name=pc.entry.title,
            manufacturer="ha-infra",
            model="PC Linux",
        )

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if not data:
            return "inconnu"
        return "allume" if data.get("online") else "eteint"

    @property
    def icon(self) -> str:
        # Icône dynamique selon l'état (pure : aucun état interne muté).
        return _STATE_ICONS.get(self.native_value, "mdi:help-circle")

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "host": self._pc.host,
            "mac": self._pc.mac,
            "sonde": f"tcp:{self._pc.host}:{self._pc.ssh_port}",
        }


class PcCpuSensor(PcSensorBase):
    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "cpu", "CPU", "mdi:cpu-64-bit")
        self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return self.status.get(ATTR_CPU)

    @property
    def extra_state_attributes(self) -> dict:
        load = self.status.get("load_avg")
        return {"load_avg": load} if load else {}


class PcRamSensor(PcSensorBase):
    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "ram", "RAM", "mdi:memory")
        self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        mem = self.status.get(ATTR_MEMORY) or {}
        return mem.get("percent")

    @property
    def extra_state_attributes(self) -> dict:
        mem = self.status.get(ATTR_MEMORY) or {}
        return {
            "used": mem.get("used_mb"),
            "total": mem.get("total_mb"),
            "unit": "MB",
        }


class PcDiskSensor(PcSensorBase):
    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "disk", "Disque", "mdi:harddisk")
        self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        disk = self.status.get(ATTR_DISK) or {}
        return disk.get("percent")

    @property
    def extra_state_attributes(self) -> dict:
        disk = self.status.get(ATTR_DISK) or {}
        return {
            "mount": disk.get("mount"),
            "used_gb": disk.get("used_gb"),
            "total_gb": disk.get("total_gb"),
        }


class PcGpuSensor(PcSensorBase):
    """GPU : % d'utilisation si détecté (NVIDIA via nvidia-smi, AMD sysfs)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "gpu", "GPU", "mdi:expansion-card")
        self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def available(self) -> bool:
        return super().available and bool(self.status.get(ATTR_GPU))

    @property
    def native_value(self):
        gpu = self.status.get(ATTR_GPU) or {}
        if gpu.get("type") == "nvidia":
            gpus = gpu.get("gpus") or []
            if gpus:
                return gpus[0].get("util_percent")
        return gpu.get("util_percent")

    @property
    def extra_state_attributes(self) -> dict:
        gpu = self.status.get(ATTR_GPU) or {}
        attrs: dict = {"type": gpu.get("type")}
        if gpu.get("type") == "nvidia":
            for i, g in enumerate(gpu.get("gpus") or []):
                suffix = f"_gpu{i}" if i else ""
                attrs[f"name{suffix}"] = g.get("name")
                attrs[f"mem_used_mb{suffix}"] = g.get("mem_used_mb")
                attrs[f"mem_total_mb{suffix}"] = g.get("mem_total_mb")
                attrs[f"temp_c{suffix}"] = g.get("temp_c")
        return attrs


class PcPowerSensor(PcSensorBase):
    """Puissance en W : prise connectée (si configurée) sinon batterie ACPI."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, pc: PcRemoteData) -> None:
        super().__init__(pc, "power", "Puissance", "mdi:flash")

    @property
    def available(self) -> bool:
        # Disponible si online, même sans status (la prise peut suffire)
        data = self.coordinator.data
        return bool(data and data.get("online")) or self._pc.external_power is not None

    @property
    def native_value(self):
        return self._pc.power_watts

    @property
    def extra_state_attributes(self) -> dict:
        battery = self.status.get(ATTR_BATTERY) or {}
        attrs = {
            "source": "prise" if self._pc.power_sensor else "batterie",
        }
        if self._pc.power_sensor:
            attrs["prise_entity"] = self._pc.power_sensor
        if battery:
            attrs["batterie_statut"] = battery.get("status")
        return attrs
