#!/usr/bin/env python3
"""Standalone CLI script to inspect connected devices on an ASUS router."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Any

import aiohttp
from asusrouter import AsusRouter
from asusrouter.modules.connection import ConnectionState
from asusrouter.modules.data import AsusData
from asusrouter.tools.connection import get_cookie_jar

ACTIONS = ("list", "check", "raw")


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from a local .env file without overriding existing env vars."""
    candidates = [path] if path is not None else [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent / ".env",
    ]
    env_path = next((p for p in candidates if p is not None and p.is_file()), None)
    if env_path is None:
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def normalize_mac(mac: str) -> str:
    """Normalize a MAC address to lowercase colon-separated format."""
    cleaned = mac.strip().lower().replace("-", ":")
    if len(cleaned) == 12 and ":" not in cleaned:
        cleaned = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return cleaned


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="List or check connected devices on an ASUS router via HTTP/HTTPS."
    )
    parser.add_argument(
        "target",
        nargs="+",
        help="Either '<host> <action>' or '<action>' (when ASUS_HOST/--host is set). Actions: list, check, raw.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Router IP address or hostname (or set ASUS_HOST in .env)",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="Router admin username (or set ASUS_USERNAME in .env)",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Router admin password (or set ASUS_PASSWORD in .env)",
    )
    parser.add_argument(
        "--protocol",
        choices=("https", "http"),
        default=None,
        help="Protocol to use (default: ASUS_PROTOCOL or https)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Optional port override (or set ASUS_PORT in .env)",
    )
    parser.add_argument(
        "--mac",
        action="append",
        default=[],
        help="MAC address to check (repeatable, used with 'check')",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Path to a custom .env file (default: ./.env)",
    )
    return parser


def resolve_args(parser: argparse.ArgumentParser, argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI args, load .env, and resolve host/action/env defaults."""
    args = parser.parse_args(argv)
    load_dotenv(args.env_file)

    if len(args.target) == 1 and args.target[0] in ACTIONS:
        args.action = args.target[0]
        args.host = args.host or os.environ.get("ASUS_HOST", "")
    elif len(args.target) == 2 and args.target[1] in ACTIONS:
        args.host = args.host or args.target[0]
        args.action = args.target[1]
    else:
        parser.error(
            f"Expected '<host> <action>' or '<action>' where action is one of {', '.join(ACTIONS)}."
        )

    args.username = args.username if args.username is not None else os.environ.get("ASUS_USERNAME", "")
    args.password = args.password if args.password is not None else os.environ.get("ASUS_PASSWORD", "")
    args.protocol = args.protocol or os.environ.get("ASUS_PROTOCOL", "https").lower()
    if args.port is None and os.environ.get("ASUS_PORT"):
        args.port = int(os.environ["ASUS_PORT"])
    return args


def _serialize_client(mac: str, dev: Any) -> dict[str, Any]:
    desc = getattr(dev, "description", None)
    conn = getattr(dev, "connection", None)
    state = getattr(dev, "state", None)
    return {
        "mac": normalize_mac(mac),
        "state": str(state),
        "name": getattr(desc, "name", None),
        "ip": getattr(conn, "ip_address", None),
        "node": getattr(conn, "node", None),
    }


async def run(args: argparse.Namespace) -> int:
    if not args.host:
        print(
            "Error: provide a router host argument, --host, or set ASUS_HOST in .env.",
            file=sys.stderr,
        )
        return 2

    if not args.username or not args.password:
        print(
            "Error: provide --username/--password or set ASUS_USERNAME and ASUS_PASSWORD in .env.",
            file=sys.stderr,
        )
        return 2

    if args.action == "check" and not args.mac:
        print("Error: 'check' requires at least one --mac argument.", file=sys.stderr)
        return 2

    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(
        cookie_jar=get_cookie_jar(), connector=connector
    ) as session:
        router = AsusRouter(
            hostname=args.host,
            username=args.username,
            password=args.password,
            use_ssl=args.protocol == "https",
            port=args.port,
            session=session,
        )
        try:
            await router.async_connect()
            clients = await router.async_get_data(AsusData.CLIENTS, force=True) or {}
        finally:
            await router.async_disconnect()

    if args.action == "raw":
        payload = [_serialize_client(mac, dev) for mac, dev in clients.items()]
        print(json.dumps(payload, indent=2, default=str))
        return 0

    online: dict[str, dict[str, Any]] = {}
    for raw_mac, dev in clients.items():
        if (
            dev.connection is None
            or dev.description is None
            or dev.connection.ip_address is None
            or dev.state is not ConnectionState.CONNECTED
        ):
            continue
        mac = normalize_mac(raw_mac)
        online[mac] = {
            "mac": mac,
            "name": dev.description.name or "",
            "ip": dev.connection.ip_address or "",
            "node": dev.connection.node or "",
        }

    if args.action == "list":
        if not online:
            print("No connected devices found.")
            return 0
        print(f"{'MAC':<19} {'IP':<16} {'NAME':<28} {'NODE'}")
        print("-" * 80)
        for item in sorted(online.values(), key=lambda x: (x["name"].lower(), x["mac"])):
            print(
                f"{item['mac']:<19} {item['ip']:<16} {item['name']:<28} {item['node']}"
            )
        print(f"\nTotal online: {len(online)}")
        return 0

    # action == "check"
    any_missing = False
    for raw_target in args.mac:
        target = normalize_mac(raw_target)
        if item := online.get(target):
            label = f" ({item['name']}, {item['ip']})" if item["name"] else f" ({item['ip']})"
            print(f"HOME      {target}{label}")
        else:
            any_missing = True
            print(f"NOT_HOME  {target}")
    return 1 if any_missing else 0


def main() -> int:
    parser = build_parser()
    args = resolve_args(parser)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
