"""Constantes de l'intégration ha_pc_remote."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "ha_pc_remote"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.BUTTON,
]

# Clés de configuration
CONF_AREA = "area_id"
CONF_HOST = "host"
CONF_NAME = "name"
CONF_MAC = "mac"
CONF_SSH_USER = "ssh_user"
CONF_SSH_KEY = "ssh_key"
CONF_SSH_PORT = "ssh_port"
CONF_POWER_SENSOR = "power_sensor"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_WAKE_CONFIRM = "wake_confirm"
CONF_SHUTDOWN_CONFIRM = "shutdown_confirm"

DEFAULT_SSH_USER = "ha-ctl"
DEFAULT_SSH_PORT = 22
DEFAULT_SCAN_INTERVAL = 60  # secondes
DEFAULT_WAKE_CONFIRM = True
DEFAULT_SHUTDOWN_CONFIRM = True

# Commandes acceptées par le wrapper ha-ctl-cmd
CMD_STATUS = "status"
CMD_SHUTDOWN = "shutdown"

# Attributs du JSON renvoyé par status.py
ATTR_HOSTNAME = "hostname"
ATTR_CPU = "cpu_percent"
ATTR_MEMORY = "memory"
ATTR_DISK = "disk"
ATTR_GPU = "gpu"
ATTR_BATTERY = "battery"
ATTR_LOAD = "load_avg"
ATTR_TS = "ts"
