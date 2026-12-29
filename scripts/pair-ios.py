#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["segno>=1.6"]
# ///
"""Generate a scannable pairing QR code for the STA iOS app.

Encodes: sta://configure?url=<tunnel-url>&token=<STA_API_TOKEN>

Scan with either:
  - Your iPhone's built-in Camera app (tap "Open in STA"), or
  - STA -> Settings -> Scan Pairing QR Code
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import segno

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = REPO_ROOT / ".env"
TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        values[key.strip()] = val
    return values


def detect_quick_tunnel_url() -> str | None:
    try:
        proc = subprocess.run(
            ["docker", "compose", "logs", "cloudflared-quick"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    matches = TRYCLOUDFLARE_RE.findall(proc.stdout + "\n" + proc.stderr)
    return matches[-1] if matches else None


def restart_quick_tunnel() -> None:
    print("Restarting cloudflared-quick for a fresh tunnel URL...", file=sys.stderr)
    subprocess.run(
        ["docker", "compose", "--profile", "quick-tunnel", "restart", "cloudflared-quick"],
        cwd=REPO_ROOT,
        check=True,
    )
    time.sleep(4)


def main() -> int:
    parser = argparse.ArgumentParser(description="Display a pairing QR code for the STA iOS app.")
    parser.add_argument("--url", help="Override backend base URL (default: auto-detect quick tunnel or .env)")
    parser.add_argument("--token", help="Override STA API bearer token (default: STA_API_TOKEN from .env)")
    parser.add_argument(
        "--restart-tunnel",
        action="store_true",
        help="Restart cloudflared-quick before reading the tunnel URL",
    )
    parser.add_argument(
        "--show-link",
        action="store_true",
        help="Also print the full sta://configure link (contains your API token)",
    )
    args = parser.parse_args()

    if args.restart_tunnel:
        restart_quick_tunnel()

    env = load_env(ENV_PATH)
    token = args.token or env.get("STA_API_TOKEN") or "dev-local-token"

    backend_url = args.url
    if not backend_url:
        backend_url = detect_quick_tunnel_url()
    if not backend_url:
        env_url = env.get("STA_PUBLIC_BASE_URL", "").strip()
        if env_url and "localhost" not in env_url and "127.0.0.1" not in env_url:
            backend_url = env_url
    if not backend_url:
        print(
            "Could not detect an active tunnel URL.\n"
            "Start the quick tunnel with `docker compose --profile quick-tunnel up -d` "
            "or pass `--url https://your-host.example.com`.",
            file=sys.stderr,
        )
        return 1

    backend_url = backend_url.rstrip("/")
    query = urlencode({"url": backend_url, "token": token})
    pairing_uri = f"sta://configure?{query}"

    print(f"\nSTA Pairing QR Code")
    print(f"Backend URL: {backend_url}")
    print(f"API Token:   {'*' * max(0, len(token) - 4)}{token[-4:] if len(token) >= 4 else '****'}")
    if args.show_link:
        print(f"Pairing URI: {pairing_uri}")
    print("\nScan with iPhone Camera (tap 'Open in STA') or STA -> Settings -> Scan Pairing QR Code:\n")

    qr = segno.make(pairing_uri, error="m")
    qr.terminal(compact=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
