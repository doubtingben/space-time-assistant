"""APNs token-based HTTP/2 push notification dispatcher & alert outbox."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.config import Settings, get_settings
from sta.models import AlertRecord, DeviceRegistration

logger = logging.getLogger(__name__)

_APNS_PROD_HOST = "https://api.push.apple.com"
_APNS_SANDBOX_HOST = "https://api.sandbox.push.apple.com"

_INTERRUPTION_LEVEL = {
    "passive": "passive",
    "active": "active",
    "time_sensitive": "time-sensitive",
}


class APNsDispatcher:
    """Sends push notifications to iOS devices using APNs JWT (.p8) authentication."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._cached_jwt: tuple[str, float] | None = None

    def is_configured(self) -> bool:
        return bool(
            self._settings.apns_key_id
            and self._settings.apns_team_id
            and self._settings.apns_auth_key_path
            and Path(self._settings.apns_auth_key_path).is_file()
        )

    def _get_jwt(self) -> str:
        now = time.time()
        if self._cached_jwt and (now - self._cached_jwt[1]) < 2700:
            return self._cached_jwt[0]
        private_key = Path(self._settings.apns_auth_key_path).read_text(encoding="utf-8")
        token = jwt.encode(
            {"iss": self._settings.apns_team_id, "iat": int(now)},
            private_key,
            algorithm="ES256",
            headers={"kid": self._settings.apns_key_id},
        )
        self._cached_jwt = (token, now)
        return token

    async def send_to_device(
        self, device: DeviceRegistration, alert: AlertRecord
    ) -> bool:
        if not self.is_configured():
            logger.debug("APNs not configured; alert %s stays available via API", alert.id)
            return False

        host = _APNS_SANDBOX_HOST if device.is_sandbox else _APNS_PROD_HOST
        url = f"{host}/3/device/{device.push_token}"
        headers = {
            "authorization": f"bearer {self._get_jwt()}",
            "apns-topic": device.bundle_id or self._settings.apns_bundle_id,
            "apns-push-type": "alert",
            "apns-priority": "10" if alert.urgency == "time_sensitive" else "5",
        }
        body = {
            "aps": {
                "alert": {"title": alert.title, "body": alert.body},
                "sound": "default",
                "interruption-level": _INTERRUPTION_LEVEL.get(alert.urgency, "active"),
                "category": "STA_ALERT",
            },
            "sta": {
                "alert_id": alert.id,
                "alert_type": alert.alert_type,
                **(alert.payload_json or {}),
            },
        }
        try:
            async with httpx.AsyncClient(http2=True, timeout=10.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                if resp.status_code == 200:
                    return True
                logger.warning("APNs push rejected (%s): %s", resp.status_code, resp.text)
                return False
        except Exception as exc:
            logger.warning("APNs delivery failed: %s", exc)
            return False


async def dispatch_pending_alerts(
    db: AsyncSession,
    dispatcher: APNsDispatcher | None = None,
) -> int:
    """Deliver all unsent AlertRecords to registered iOS devices via APNs."""
    apns = dispatcher or APNsDispatcher()
    if not apns.is_configured():
        return 0

    devices = list(
        (
            await db.execute(
                select(DeviceRegistration).where(DeviceRegistration.platform == "ios")
            )
        ).scalars().all()
    )
    if not devices:
        return 0

    pending = list(
        (
            await db.execute(
                select(AlertRecord).where(AlertRecord.delivered.is_(False)).limit(50)
            )
        ).scalars().all()
    )

    sent_count = 0
    now = datetime.now(UTC)
    for alert in pending:
        any_ok = False
        for device in devices:
            if await apns.send_to_device(device, alert):
                any_ok = True
        if any_ok:
            alert.delivered = True
            alert.delivered_at = now
            sent_count += 1

    if sent_count:
        await db.flush()
    return sent_count
