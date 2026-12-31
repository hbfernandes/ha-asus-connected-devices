"""DataUpdateCoordinator for ASUS Connected Devices."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AsusConnectedDevicesClient, AsusRouterError, ConnectedDevice, normalize_mac
from .const import (
    CONF_CONSIDER_HOME,
    CONF_DEVICE_NAMES,
    CONF_TRACKED_DEVICES,
    CONF_UPDATE_INTERVAL,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_UPDATE_INTERVAL,
    LOGGER,
)


@dataclass
class TrackedDeviceState:
    """State of a single tracked device."""

    mac: str
    name: str | None = None
    ip_address: str | None = None
    node: str | None = None
    last_seen: datetime | None = None
    is_connected: bool = False


def update_tracked_states(
    states: dict[str, TrackedDeviceState],
    online_devices: dict[str, ConnectedDevice],
    now: datetime,
    consider_home: int,
) -> dict[str, TrackedDeviceState]:
    """Update tracked device states from the latest online client snapshot."""
    for mac, state in states.items():
        if dev := online_devices.get(mac):
            if dev.name:
                state.name = dev.name
            state.ip_address = dev.ip
            state.node = dev.node
            state.last_seen = now
            state.is_connected = True
        elif state.is_connected:
            still_home = (
                state.last_seen is not None
                and (now - state.last_seen).total_seconds() < consider_home
            )
            state.is_connected = still_home
            if not still_home:
                state.ip_address = None
                state.node = None

    return dict(states)


class AsusConnectedDevicesCoordinator(
    DataUpdateCoordinator[dict[str, TrackedDeviceState]]
):
    """Coordinator that polls the ASUS router and tracks watched MACs."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: AsusConnectedDevicesClient,
    ) -> None:
        update_interval: int = entry.options.get(
            CONF_UPDATE_INTERVAL,
            entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        self.consider_home: int = entry.options.get(
            CONF_CONSIDER_HOME,
            entry.data.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME),
        )
        raw_tracked: list[str] = entry.options.get(
            CONF_TRACKED_DEVICES,
            entry.data.get(CONF_TRACKED_DEVICES, []),
        )
        device_names: dict[str, str] = entry.options.get(
            CONF_DEVICE_NAMES,
            entry.data.get(CONF_DEVICE_NAMES, {}),
        )

        self.tracked_devices: list[str] = [normalize_mac(mac) for mac in raw_tracked]
        self._states: dict[str, TrackedDeviceState] = {
            mac: TrackedDeviceState(mac=mac, name=device_names.get(mac))
            for mac in self.tracked_devices
        }

        super().__init__(
            hass,
            LOGGER,
            name="ASUS Connected Devices",
            update_interval=timedelta(seconds=update_interval),
            config_entry=entry,
        )
        self.entry = entry
        self.client = client

    @property
    def router_unique_id(self) -> str:
        """Return unique ID for the router device."""
        return self.entry.unique_id or self.entry.entry_id

    @property
    def router_device_info(self) -> dict[str, Any]:
        """Return DeviceInfo for the router hub."""
        return self.client.build_device_info(self.router_unique_id)

    async def _async_update_data(self) -> dict[str, TrackedDeviceState]:
        try:
            online_devices = await self.client.async_get_connected_devices()
        except (AsusRouterError, OSError) as err:
            raise UpdateFailed(f"Failed to update connected devices: {err}") from err

        return update_tracked_states(
            self._states,
            online_devices,
            dt_util.utcnow(),
            self.consider_home,
        )
