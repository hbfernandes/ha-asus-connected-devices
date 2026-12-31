# ha-asus-connected-devices

A lightweight Home Assistant custom integration (and standalone CLI script) to track selected connected devices on an ASUS router as `device_tracker` presence entities, installable via HACS.

Unlike the full Home Assistant core `asuswrt` integration, this integration only creates `device_tracker` entities for the specific devices you select from the UI.

## Repository layout

### Home Assistant integration

Lives under `custom_components/asus_connected_devices`.

What it provides:

- 2-step native Home Assistant config flow:
  1. Connect to your ASUS router over HTTP or HTTPS (`asusrouter`)
  2. Pick devices of interest from a live multi-select list (plus optional manual MAC entry for offline devices)
- `device_tracker` (`ScannerEntity`) entities **only** for your selected MAC addresses (attachable to Home Assistant `Person` entities)
- Single `DataUpdateCoordinator` polling on a configurable `update_interval`
- Configurable `consider_home` grace period to avoid false `not_home` flaps when phones sleep
- Options flow to add/remove tracked devices or tune intervals at any time (unchecked devices are automatically pruned)

Current baseline:

- Home Assistant: `2026.12.4`
- `asusrouter`: `1.21.4`

### Root CLI script

Lives at the repository root as `connected_devices.py`.

What it provides:

- `list` — prints a table of currently online clients (MAC, IP, name, AiMesh node)
- `check` — checks whether one or more specific MAC addresses are currently connected
- `raw` — dumps raw client payloads as JSON for debugging

## Home Assistant integration

### Install with HACS

1. Add this repository as a custom HACS repository.
2. Choose category `Integration`.
3. Install `ASUS Connected Devices`.
4. Restart Home Assistant.
5. Add `ASUS Connected Devices` from `Settings -> Devices & services`.

### Install manually

Copy `custom_components/asus_connected_devices` into your Home Assistant `config/custom_components/asus_connected_devices` directory, then restart Home Assistant.

### Configuration

1. Enter your router host/IP, username, password, protocol (`HTTPS` or `HTTP`), and optional port.
2. Select the devices you want to track from the live connected devices dropdown (and/or paste additional MAC addresses for offline devices).
3. Set `update_interval` (default `30`s) and `consider_home` (default `180`s).

You can edit your tracked devices and intervals anytime via **Configure** (Options Flow).

## Root CLI script

### Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Usage

List online devices:

```bash
python connected_devices.py 192.168.1.1 list --username admin --password YOUR_PASSWORD
```

Check specific MAC addresses:

```bash
python connected_devices.py 192.168.1.1 check --mac aa:bb:cc:dd:ee:ff --mac 11:22:33:44:55:66 --username admin --password YOUR_PASSWORD
```

Use HTTP instead of HTTPS (or specify a custom port):

```bash
python connected_devices.py 192.168.1.1 list --protocol http --port 80 --username admin --password YOUR_PASSWORD
```

Using a local `.env` file (automatically loaded, ignored by git):

```bash
cp .env.example .env
# Edit .env with your ASUS_HOST, ASUS_USERNAME, ASUS_PASSWORD, etc.
python connected_devices.py list
python connected_devices.py check --mac aa:bb:cc:dd:ee:ff
python connected_devices.py raw
```

Or using exported environment variables:

```bash
export ASUS_HOST=192.168.1.1
export ASUS_USERNAME=admin
export ASUS_PASSWORD=YOUR_PASSWORD
python connected_devices.py list
```
