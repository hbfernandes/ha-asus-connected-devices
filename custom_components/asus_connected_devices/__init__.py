"""The ASUS Connected Devices integration."""

from __future__ import annotations

from homeassistant.components.device_tracker import DOMAIN as TRACKER_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .api import AsusConnectedDevicesClient, AsusRouterError
from .const import DOMAIN
from .coordinator import AsusConnectedDevicesCoordinator

PLATFORMS: list[Platform] = [Platform.DEVICE_TRACKER]

AsusConnectedDevicesConfigEntry = ConfigEntry[AsusConnectedDevicesCoordinator]


async def async_update_listener(
    hass: HomeAssistant, entry: AsusConnectedDevicesConfigEntry
) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(
    hass: HomeAssistant, entry: AsusConnectedDevicesConfigEntry
) -> bool:
    """Set up ASUS Connected Devices from a config entry."""
    client = AsusConnectedDevicesClient(hass, entry.data)
    try:
        await client.async_connect()
    except (AsusRouterError, OSError) as err:
        await client.async_disconnect()
        raise ConfigEntryNotReady(f"Unable to connect to ASUS router: {err}") from err

    coordinator = AsusConnectedDevicesCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.async_disconnect()
        raise

    entry.runtime_data = coordinator

    # Ensure the router hub device exists before tracked devices link to it.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        **coordinator.router_device_info,
    )

    # Remove stale device_tracker entities for MACs unchecked in Options Flow.
    entity_reg = er.async_get(hass)
    tracked_set = set(coordinator.tracked_devices)
    for entity_entry in er.async_entries_for_config_entry(entity_reg, entry.entry_id):
        if (
            entity_entry.domain == TRACKER_DOMAIN
            and entity_entry.unique_id not in tracked_set
        ):
            entity_reg.async_remove(entity_entry.entity_id)

    entry.async_on_unload(entry.add_update_listener(async_update_listener))

    async def _async_close_on_stop(event: Event) -> None:
        await client.async_disconnect()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_close_on_stop)
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: AsusConnectedDevicesConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.client.async_disconnect()
    return unload_ok
