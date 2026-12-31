"""Async HTTP/HTTPS client wrapper around asusrouter."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any

from asusrouter import AsusRouter, AsusRouterError
from asusrouter.modules.client import AsusClient
from asusrouter.modules.connection import ConnectionState
from asusrouter.modules.data import AsusData
from asusrouter.tools.connection import get_cookie_jar

from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_PROTOCOL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    DeviceInfo,
    format_mac,
)

from .const import DEFAULT_PROTOCOL, DOMAIN, MANUFACTURER, PROTOCOL_HTTPS

_MAC_PATTERN = re.compile(r"^([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}$")
_MAC_COMPACT_PATTERN = re.compile(r"^[0-9a-fA-F]{12}$")


def normalize_mac(mac: str) -> str:
    """Validate and normalize a MAC address to lowercase colon-separated form."""
    cleaned = mac.strip()
    if _MAC_COMPACT_PATTERN.match(cleaned):
        cleaned = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    elif not _MAC_PATTERN.match(cleaned):
        raise ValueError(f"Invalid MAC address: {mac}")
    return format_mac(cleaned)


def parse_manual_macs(raw: str | None) -> list[str]:
    """Parse a comma- or newline-separated list of MAC addresses."""
    if not raw or not raw.strip():
        return []
    result: list[str] = []
    seen: set[str] = set()
    for token in re.split(r"[\s,;]+", raw.strip()):
        if not token:
            continue
        mac = normalize_mac(token)
        if mac not in seen:
            seen.add(mac)
            result.append(mac)
    return result


def clean_client_name(name: str | None, mac: str) -> str | None:
    """Return a friendly client name, ignoring values that just repeat the MAC."""
    if not name or not name.strip():
        return None
    stripped = name.strip()
    try:
        if normalize_mac(stripped) == mac:
            return None
    except ValueError:
        pass
    return stripped


@dataclass(frozen=True)
class ConnectedDevice:
    """Representation of an online client reported by the ASUS router."""

    mac: str
    name: str | None
    ip: str | None
    node: str | None


class AsusConnectedDevicesClient:
    """Async client for fetching connected devices from an ASUS router."""

    def __init__(self, hass: HomeAssistant, conf: Mapping[str, Any]) -> None:
        self._host: str = conf[CONF_HOST]
        protocol: str = conf.get(CONF_PROTOCOL, DEFAULT_PROTOCOL)
        port: int | None = conf.get(CONF_PORT) or None

        session = async_create_clientsession(
            hass,
            cookie_jar=get_cookie_jar(),
        )
        self._api = AsusRouter(
            hostname=self._host,
            username=conf[CONF_USERNAME],
            password=conf.get(CONF_PASSWORD, ""),
            use_ssl=protocol == PROTOCOL_HTTPS,
            port=port,
            session=session,
        )

        self._configuration_url: str = f"{protocol}://{self._host}"
        self._label_mac: str | None = None
        self._firmware: str | None = None
        self._model: str | None = None
        self._model_id: str | None = None
        self._serial_number: str | None = None

    @property
    def host(self) -> str:
        """Return router host."""
        return self._host

    @property
    def is_connected(self) -> bool:
        """Return True if the router session is connected."""
        return bool(self._api.connected)

    @property
    def label_mac(self) -> str | None:
        """Return formatted router MAC address if available."""
        return self._label_mac

    async def async_connect(self) -> None:
        """Connect to the router and load its identity metadata."""
        await self._api.async_connect()
        identity = await self._api.async_get_identity()

        if mac := getattr(identity, "mac", None):
            self._label_mac = format_mac(str(mac))
        if webpanel := getattr(self._api, "webpanel", None):
            self._configuration_url = webpanel
        if firmware := getattr(identity, "firmware", None):
            self._firmware = str(firmware)
        self._model = getattr(identity, "model", None)
        self._model_id = getattr(identity, "product_id", None)
        if serial := getattr(identity, "serial", None):
            self._serial_number = str(serial)

    async def async_disconnect(self) -> None:
        """Disconnect from the router."""
        await self._api.async_disconnect()

    async def async_get_connected_devices(self) -> dict[str, ConnectedDevice]:
        """Return currently online clients keyed by normalized MAC address."""
        api_devices: dict[str, AsusClient] = await self._api.async_get_data(
            AsusData.CLIENTS, force=True
        )
        if not api_devices:
            return {}

        connected: dict[str, ConnectedDevice] = {}
        for raw_mac, dev in api_devices.items():
            if (
                dev.connection is None
                or dev.description is None
                or dev.connection.ip_address is None
                or dev.state is not ConnectionState.CONNECTED
            ):
                continue
            mac = format_mac(raw_mac)
            connected[mac] = ConnectedDevice(
                mac=mac,
                name=clean_client_name(dev.description.name, mac),
                ip=dev.connection.ip_address,
                node=dev.connection.node,
            )
        return connected

    def build_device_info(self, unique_id: str) -> DeviceInfo:
        """Return DeviceInfo for the ASUS router hub."""
        info = DeviceInfo(
            identifiers={(DOMAIN, unique_id)},
            name=self._host,
            manufacturer=MANUFACTURER,
            model=self._model or "ASUS Router",
            model_id=self._model_id,
            serial_number=self._serial_number,
            sw_version=self._firmware,
            configuration_url=self._configuration_url,
        )
        if self._label_mac:
            info["connections"] = {(CONNECTION_NETWORK_MAC, self._label_mac)}
        return info


__all__ = [
    "AsusConnectedDevicesClient",
    "AsusRouterError",
    "ConnectedDevice",
    "clean_client_name",
    "normalize_mac",
    "parse_manual_macs",
]
