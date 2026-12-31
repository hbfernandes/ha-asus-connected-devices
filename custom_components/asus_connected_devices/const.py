"""Constants for the ASUS Connected Devices integration."""

import logging

DOMAIN = "asus_connected_devices"
LOGGER = logging.getLogger(__package__)

MANUFACTURER = "ASUS"

PROTOCOL_HTTP = "http"
PROTOCOL_HTTPS = "https"
DEFAULT_PROTOCOL = PROTOCOL_HTTPS

CONF_UPDATE_INTERVAL = "update_interval"
CONF_CONSIDER_HOME = "consider_home"
CONF_TRACKED_DEVICES = "tracked_devices"
CONF_MANUAL_MACS = "manual_macs"
CONF_DEVICE_NAMES = "device_names"

DEFAULT_UPDATE_INTERVAL = 30
DEFAULT_CONSIDER_HOME = 180
