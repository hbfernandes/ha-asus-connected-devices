"""Unit tests for core logic of ASUS Connected Devices."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest


def _install_stubs() -> None:
    """Install minimal homeassistant and asusrouter stubs for standalone testing."""
    if "homeassistant" in sys.modules:
        return

    def _mod(name: str, **attrs: object) -> types.ModuleType:
        m = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(m, key, value)
        sys.modules[name] = m
        return m

    _mod("homeassistant")
    _mod("homeassistant.components")
    _mod("homeassistant.components.device_tracker", DOMAIN="device_tracker", ScannerEntity=object)
    _mod(
        "homeassistant.const",
        CONF_HOST="host",
        CONF_PASSWORD="password",
        CONF_PORT="port",
        CONF_PROTOCOL="protocol",
        CONF_USERNAME="username",
        EVENT_HOMEASSISTANT_STOP="homeassistant_stop",
        Platform=types.SimpleNamespace(DEVICE_TRACKER="device_tracker"),
    )
    _mod("homeassistant.core", Event=object, HomeAssistant=object, callback=lambda fn: fn)
    _mod("homeassistant.exceptions", ConfigEntryNotReady=Exception)

    class _DummyConfigEntry:
        def __class_getitem__(cls, item):
            return cls

    _mod(
        "homeassistant.config_entries",
        ConfigEntry=_DummyConfigEntry,
        ConfigFlow=object,
        ConfigFlowResult=dict,
        OptionsFlow=object,
    )
    _mod("homeassistant.helpers")
    _mod("homeassistant.helpers.aiohttp_client", async_create_clientsession=lambda *a, **kw: None)
    _mod("homeassistant.helpers.entity_registry")

    def _format_mac(mac: str) -> str:
        clean = mac.strip().lower().replace("-", ":")
        return clean

    _mod(
        "homeassistant.helpers.device_registry",
        CONNECTION_NETWORK_MAC="mac",
        DeviceInfo=dict,
        format_mac=_format_mac,
    )

    class _DummyCoordinator:
        def __class_getitem__(cls, item):
            return cls

    _mod(
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=_DummyCoordinator,
        UpdateFailed=Exception,
    )
    _mod("homeassistant.util")
    _mod("homeassistant.util.dt", utcnow=lambda: datetime.now(timezone.utc))

    _mod("aiohttp", ClientSession=object, TCPConnector=object)
    _mod("asusrouter", AsusRouter=object, AsusRouterError=Exception)
    _mod("asusrouter.modules")
    _mod("asusrouter.modules.client", AsusClient=object)

    class _ConnectionState:
        CONNECTED = "connected"
        DISCONNECTED = "disconnected"

    _mod("asusrouter.modules.connection", ConnectionState=_ConnectionState)
    _mod("asusrouter.modules.data", AsusData=types.SimpleNamespace(CLIENTS="clients"))
    _mod("asusrouter.tools")
    _mod("asusrouter.tools.connection", get_cookie_jar=lambda: None)


_install_stubs()

from custom_components.asus_connected_devices.api import (  # noqa: E402
    ConnectedDevice,
    clean_client_name,
    normalize_mac,
    parse_manual_macs,
)
from custom_components.asus_connected_devices.coordinator import (  # noqa: E402
    TrackedDeviceState,
    update_tracked_states,
)
import connected_devices  # noqa: E402


class TestMacHelpers(unittest.TestCase):
    """Tests for MAC normalization, parsing, and name cleaning."""

    def test_normalize_mac_formats(self) -> None:
        self.assertEqual(normalize_mac("AA:BB:CC:DD:EE:FF"), "aa:bb:cc:dd:ee:ff")
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"), "aa:bb:cc:dd:ee:ff")
        self.assertEqual(normalize_mac("AABBCCDDEEFF"), "aa:bb:cc:dd:ee:ff")

    def test_normalize_mac_invalid(self) -> None:
        with self.assertRaises(ValueError):
            normalize_mac("not-a-mac")
        with self.assertRaises(ValueError):
            normalize_mac("aa:bb:cc:dd:ee")

    def test_parse_manual_macs(self) -> None:
        raw = "AA:BB:CC:DD:EE:FF, 11-22-33-44-55-66\naabbccddeeff"
        self.assertEqual(
            parse_manual_macs(raw),
            ["aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66"],
        )
        self.assertEqual(parse_manual_macs(""), [])
        self.assertEqual(parse_manual_macs(None), [])

    def test_clean_client_name(self) -> None:
        mac = "aa:bb:cc:dd:ee:ff"
        self.assertEqual(clean_client_name("My Phone", mac), "My Phone")
        self.assertIsNone(clean_client_name("AA:BB:CC:DD:EE:FF", mac))
        self.assertIsNone(clean_client_name("  ", mac))
        self.assertIsNone(clean_client_name(None, mac))


class TestCoordinatorTracking(unittest.TestCase):
    """Tests for tracked device state transitions and consider_home."""

    def test_consider_home_lifecycle(self) -> None:
        mac = "aa:bb:cc:dd:ee:ff"
        t0 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
        states = {mac: TrackedDeviceState(mac=mac, name="Initial")}

        # Device appears online
        online = {
            mac: ConnectedDevice(
                mac=mac, name="iPhone", ip="192.168.1.50", node="11:22:33:44:55:66"
            )
        }
        update_tracked_states(states, online, t0, consider_home=180)
        self.assertTrue(states[mac].is_connected)
        self.assertEqual(states[mac].name, "iPhone")
        self.assertEqual(states[mac].ip_address, "192.168.1.50")
        self.assertEqual(states[mac].node, "11:22:33:44:55:66")
        self.assertEqual(states[mac].last_seen, t0)

        # Device disappears, still within consider_home (120s < 180s)
        t1 = t0 + timedelta(seconds=120)
        update_tracked_states(states, {}, t1, consider_home=180)
        self.assertTrue(states[mac].is_connected)

        # Device still gone past consider_home (180s >= 180s) -> not_home
        t2 = t0 + timedelta(seconds=180)
        update_tracked_states(states, {}, t2, consider_home=180)
        self.assertFalse(states[mac].is_connected)
        self.assertIsNone(states[mac].ip_address)
        self.assertIsNone(states[mac].node)
        self.assertEqual(states[mac].name, "iPhone")

        # Device reconnects
        t3 = t0 + timedelta(seconds=300)
        update_tracked_states(states, online, t3, consider_home=180)
        self.assertTrue(states[mac].is_connected)
        self.assertEqual(states[mac].last_seen, t3)

    def test_zero_consider_home_marks_away_immediately(self) -> None:
        mac = "aa:bb:cc:dd:ee:ff"
        t0 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
        states = {mac: TrackedDeviceState(mac=mac)}
        online = {mac: ConnectedDevice(mac=mac, name="Laptop", ip="192.168.1.10", node=None)}

        update_tracked_states(states, online, t0, consider_home=0)
        self.assertTrue(states[mac].is_connected)

        update_tracked_states(states, {}, t0 + timedelta(seconds=1), consider_home=0)
        self.assertFalse(states[mac].is_connected)


class TestDotenvSupport(unittest.TestCase):
    """Tests for local .env loading and CLI arg resolution."""

    def test_load_dotenv_and_resolve_args(self) -> None:
        env_keys = (
            "ASUS_HOST",
            "ASUS_USERNAME",
            "ASUS_PASSWORD",
            "ASUS_PROTOCOL",
            "ASUS_PORT",
        )
        saved = {k: os.environ.pop(k, None) for k in env_keys}
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                env_file = Path(tmpdir) / ".env"
                env_file.write_text(
                    "# comment\n"
                    "ASUS_HOST=192.168.50.1\n"
                    "export ASUS_USERNAME='admin'\n"
                    'ASUS_PASSWORD="secret=pass"\n'
                    "ASUS_PROTOCOL=http\n"
                    "ASUS_PORT=8080\n",
                    encoding="utf-8",
                )
                parser = connected_devices.build_parser()
                args = connected_devices.resolve_args(
                    parser, ["--env-file", str(env_file)]
                )
                self.assertEqual(args.host, "192.168.50.1")
                self.assertEqual(args.action, "list")
                self.assertEqual(args.username, "admin")
                self.assertEqual(args.password, "secret=pass")
                self.assertEqual(args.protocol, "http")
                self.assertEqual(args.port, 8080)

                check_args = connected_devices.resolve_args(
                    parser,
                    ["check", "aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66", "--env-file", str(env_file)],
                )
                self.assertEqual(check_args.action, "check")
                self.assertEqual(
                    check_args.mac, ["aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66"]
                )
        finally:
            for k in env_keys:
                os.environ.pop(k, None)
                if saved[k] is not None:
                    os.environ[k] = saved[k]


if __name__ == "__main__":
    unittest.main()
