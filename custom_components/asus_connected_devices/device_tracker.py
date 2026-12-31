"""Device tracker platform for ASUS Connected Devices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AsusConnectedDevicesConfigEntry
from .const import DOMAIN
from .coordinator import AsusConnectedDevicesCoordinator, TrackedDeviceState


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AsusConnectedDevicesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up tracked device entities for the configured MAC addresses."""
    coordinator = entry.runtime_data
    async_add_entities(
        AsusTrackedDevice(coordinator, mac) for mac in coordinator.tracked_devices
    )


class AsusTrackedDevice(
    CoordinatorEntity[AsusConnectedDevicesCoordinator], ScannerEntity
):
    """Representation of a tracked client on an ASUS router."""

    def __init__(
        self,
        coordinator: AsusConnectedDevicesCoordinator,
        mac: str,
    ) -> None:
        """Initialize the tracked device entity."""
        super().__init__(coordinator)
        self._mac = mac
        self._attr_unique_id = mac
        state = self._state
        self._attr_name = (state.name if state and state.name else None) or mac.replace(
            ":", "_"
        )

    @property
    def _state(self) -> TrackedDeviceState | None:
        """Return current tracked state from coordinator data."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get(self._mac)

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info linking the client to the ASUS router hub."""
        info = DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, self._mac)},
            via_device=(DOMAIN, self.coordinator.router_unique_id),
        )
        if state := self._state:
            if state.name:
                info["name"] = state.name
        return info

    @property
    def is_connected(self) -> bool:
        """Return True if the device is currently considered connected."""
        state = self._state
        return state.is_connected if state is not None else False

    @property
    def mac_address(self) -> str:
        """Return the MAC address of the device."""
        return self._mac

    @property
    def ip_address(self) -> str | None:
        """Return the IP address of the device when connected."""
        state = self._state
        return state.ip_address if state is not None else None

    @property
    def hostname(self) -> str | None:
        """Return the hostname of the device."""
        state = self._state
        return state.name if state is not None else None

    @property
    def icon(self) -> str:
        """Return icon reflecting connection state."""
        return "mdi:lan-connect" if self.is_connected else "mdi:lan-disconnect"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        attrs: dict[str, Any] = {}
        if state := self._state:
            if state.last_seen is not None:
                attrs["last_seen"] = state.last_seen.isoformat()
            if state.node:
                attrs["connected_to"] = state.node
        return attrs
