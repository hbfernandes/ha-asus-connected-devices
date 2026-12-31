"""Config flow and options flow for ASUS Connected Devices."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_PROTOCOL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    AsusConnectedDevicesClient,
    AsusRouterError,
    ConnectedDevice,
    normalize_mac,
    parse_manual_macs,
)
from .const import (
    CONF_CONSIDER_HOME,
    CONF_DEVICE_NAMES,
    CONF_MANUAL_MACS,
    CONF_TRACKED_DEVICES,
    CONF_UPDATE_INTERVAL,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_PROTOCOL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    LOGGER,
    PROTOCOL_HTTP,
    PROTOCOL_HTTPS,
)


def _is_auth_error(err: Exception) -> bool:
    """Return True if an exception indicates invalid router credentials."""
    msg = str(err).lower()
    return any(
        token in msg
        for token in ("auth", "password", "login", "credential", "unauthorized", "401")
    )


def _build_device_options(
    online_devices: dict[str, ConnectedDevice],
    existing_macs: list[str] | None = None,
    existing_names: dict[str, str] | None = None,
) -> list[SelectOptionDict]:
    """Build sorted multi-select options from online and previously tracked devices."""
    labels: dict[str, str] = {}
    cached_names = existing_names or {}

    for mac, dev in online_devices.items():
        name = dev.name or cached_names.get(mac)
        labels[mac] = f"{name} ({mac})" if name else mac

    for mac in existing_macs or []:
        norm = normalize_mac(mac)
        if norm not in labels:
            name = cached_names.get(norm)
            suffix = "offline"
            labels[norm] = (
                f"{name} ({norm}, {suffix})" if name else f"{norm} ({suffix})"
            )

    return [
        SelectOptionDict(value=mac, label=label)
        for mac, label in sorted(labels.items(), key=lambda item: item[1].lower())
    ]


def _merge_tracked_devices(
    selected: list[str],
    manual_raw: str | None,
) -> list[str]:
    """Combine multi-select MACs and optional manually entered MACs."""
    merged: list[str] = []
    seen: set[str] = set()
    for mac in [*selected, *parse_manual_macs(manual_raw)]:
        norm = normalize_mac(mac)
        if norm not in seen:
            seen.add(norm)
            merged.append(norm)
    return merged


def _build_device_names(
    tracked_macs: list[str],
    online_devices: dict[str, ConnectedDevice],
    existing_names: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a map of tracked MAC -> friendly name."""
    names: dict[str, str] = {}
    cached = existing_names or {}
    for mac in tracked_macs:
        if (dev := online_devices.get(mac)) and dev.name:
            names[mac] = dev.name
        elif cached_name := cached.get(mac):
            names[mac] = cached_name
    return names


class AsusConnectedDevicesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ASUS Connected Devices."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._connection_data: dict[str, Any] = {}
        self._online_devices: dict[str, ConnectedDevice] = {}

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> AsusConnectedDevicesOptionsFlow:
        """Return the options flow handler."""
        return AsusConnectedDevicesOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: Configure and validate the ASUS router connection."""
        errors: dict[str, str] = {}

        if user_input is not None:
            client = AsusConnectedDevicesClient(self.hass, user_input)
            try:
                await client.async_connect()
                self._online_devices = await client.async_get_connected_devices()
            except (AsusRouterError, OSError) as err:
                LOGGER.debug("Failed to connect to ASUS router: %s", err)
                errors["base"] = "invalid_auth" if _is_auth_error(err) else "cannot_connect"
            except Exception:
                LOGGER.exception("Unexpected error connecting to ASUS router")
                errors["base"] = "unknown"
            else:
                unique_id = client.label_mac or user_input[CONF_HOST]
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                self._connection_data = {
                    CONF_HOST: user_input[CONF_HOST],
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                    CONF_PROTOCOL: user_input[CONF_PROTOCOL],
                }
                if port := user_input.get(CONF_PORT):
                    self._connection_data[CONF_PORT] = port

                return await self.async_step_devices()
            finally:
                await client.async_disconnect()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST, default=(user_input or {}).get(CONF_HOST, "")
                ): str,
                vol.Required(
                    CONF_USERNAME, default=(user_input or {}).get(CONF_USERNAME, "")
                ): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(
                    CONF_PROTOCOL,
                    default=(user_input or {}).get(CONF_PROTOCOL, DEFAULT_PROTOCOL),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=PROTOCOL_HTTPS, label="HTTPS"),
                            SelectOptionDict(value=PROTOCOL_HTTP, label="HTTP"),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: Select devices of interest and polling parameters."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                tracked = _merge_tracked_devices(
                    user_input.get(CONF_TRACKED_DEVICES, []),
                    user_input.get(CONF_MANUAL_MACS),
                )
            except ValueError:
                errors["base"] = "invalid_mac"
            else:
                if not tracked:
                    errors["base"] = "no_devices_selected"
                else:
                    device_names = _build_device_names(tracked, self._online_devices)
                    data = {
                        **self._connection_data,
                        CONF_TRACKED_DEVICES: tracked,
                        CONF_DEVICE_NAMES: device_names,
                        CONF_UPDATE_INTERVAL: user_input[CONF_UPDATE_INTERVAL],
                        CONF_CONSIDER_HOME: user_input[CONF_CONSIDER_HOME],
                    }
                    return self.async_create_entry(
                        title=self._connection_data[CONF_HOST],
                        data=data,
                    )

        options = _build_device_options(self._online_devices)
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_TRACKED_DEVICES,
                    default=(user_input or {}).get(CONF_TRACKED_DEVICES, []),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_MANUAL_MACS,
                    default=(user_input or {}).get(CONF_MANUAL_MACS, ""),
                ): TextSelector(TextSelectorConfig(multiline=True)),
                vol.Required(
                    CONF_UPDATE_INTERVAL,
                    default=(user_input or {}).get(
                        CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
                vol.Required(
                    CONF_CONSIDER_HOME,
                    default=(user_input or {}).get(
                        CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=900)),
            }
        )

        return self.async_show_form(
            step_id="devices",
            data_schema=schema,
            errors=errors,
        )


class AsusConnectedDevicesOptionsFlow(OptionsFlow):
    """Handle options flow for updating tracked devices and polling settings."""

    def __init__(self) -> None:
        """Initialize the options flow."""
        self._online_devices: dict[str, ConnectedDevice] = {}

    async def _async_fetch_online_devices(self) -> dict[str, ConnectedDevice]:
        """Fetch live connected devices from the router, falling back gracefully."""
        coordinator = getattr(self.config_entry, "runtime_data", None)
        if coordinator is not None:
            try:
                return await coordinator.client.async_get_connected_devices()
            except (AsusRouterError, OSError) as err:
                LOGGER.warning("Could not refresh live device list: %s", err)
                return {}

        client = AsusConnectedDevicesClient(self.hass, self.config_entry.data)
        try:
            await client.async_connect()
            return await client.async_get_connected_devices()
        except (AsusRouterError, OSError) as err:
            LOGGER.warning("Could not fetch live device list: %s", err)
            return {}
        finally:
            await client.async_disconnect()

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage tracked devices and polling options."""
        errors: dict[str, str] = {}

        if not self._online_devices:
            self._online_devices = await self._async_fetch_online_devices()

        current_tracked: list[str] = self.config_entry.options.get(
            CONF_TRACKED_DEVICES,
            self.config_entry.data.get(CONF_TRACKED_DEVICES, []),
        )
        current_names: dict[str, str] = self.config_entry.options.get(
            CONF_DEVICE_NAMES,
            self.config_entry.data.get(CONF_DEVICE_NAMES, {}),
        )
        current_interval: int = self.config_entry.options.get(
            CONF_UPDATE_INTERVAL,
            self.config_entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        current_consider_home: int = self.config_entry.options.get(
            CONF_CONSIDER_HOME,
            self.config_entry.data.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME),
        )

        if user_input is not None:
            try:
                tracked = _merge_tracked_devices(
                    user_input.get(CONF_TRACKED_DEVICES, []),
                    user_input.get(CONF_MANUAL_MACS),
                )
            except ValueError:
                errors["base"] = "invalid_mac"
            else:
                if not tracked:
                    errors["base"] = "no_devices_selected"
                else:
                    device_names = _build_device_names(
                        tracked, self._online_devices, current_names
                    )
                    return self.async_create_entry(
                        title="",
                        data={
                            CONF_TRACKED_DEVICES: tracked,
                            CONF_DEVICE_NAMES: device_names,
                            CONF_UPDATE_INTERVAL: user_input[CONF_UPDATE_INTERVAL],
                            CONF_CONSIDER_HOME: user_input[CONF_CONSIDER_HOME],
                        },
                    )

        options = _build_device_options(
            self._online_devices, current_tracked, current_names
        )
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_TRACKED_DEVICES,
                    default=(user_input or {}).get(
                        CONF_TRACKED_DEVICES, current_tracked
                    ),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_MANUAL_MACS,
                    default=(user_input or {}).get(CONF_MANUAL_MACS, ""),
                ): TextSelector(TextSelectorConfig(multiline=True)),
                vol.Required(
                    CONF_UPDATE_INTERVAL,
                    default=(user_input or {}).get(
                        CONF_UPDATE_INTERVAL, current_interval
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
                vol.Required(
                    CONF_CONSIDER_HOME,
                    default=(user_input or {}).get(
                        CONF_CONSIDER_HOME, current_consider_home
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=900)),
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
