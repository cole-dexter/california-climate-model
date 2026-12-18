"""
Homelab multi-channel alerting for California wildfire proximity, Red Flag Warnings,
and smoke/AQI hazards.

Supported zero-cost & self-hosted notification channels:
- Home Assistant (native REST notify service w/ iOS/Android Critical Alerts + HA event bus)
- ntfy (self-hosted or ntfy.sh)
- Discord (rich embeds)
- Slack (Block Kit incoming webhook)
- Apprise universal notification router (80+ services: Telegram, Pushover, Gotify, Email/SMTP, Matrix, etc.)
- Generic JSON webhook (n8n, Node-RED, Home Assistant webhook triggers)
"""

from typing import Dict, Any, List, Optional
import httpx

from .config import config
from .logging import ClimateModelLogger

logger = ClimateModelLogger("alerts")

RISK_ORDER = {
    "low": 0,
    "moderate": 1,
    "high": 2,
    "very_high": 3,
    "extreme": 4,
}


def should_trigger_alert(risk_level: str, red_flag_warning: bool) -> bool:
    """Determine if a station/location meets configured homelab alert thresholds."""
    if red_flag_warning:
        return True
    min_rank = RISK_ORDER.get(config.alert_min_risk_level.lower(), 3)
    curr_rank = RISK_ORDER.get(risk_level.lower(), 0)
    return curr_rank >= min_rank


def get_configured_alert_channels() -> List[Dict[str, Any]]:
    """Return all supported notification channels and whether each is currently configured."""
    apprise_list = [u.strip() for u in (config.apprise_urls or "").split(",") if u.strip()]
    return [
        {
            "id": "home_assistant",
            "name": "Home Assistant",
            "configured": bool(config.home_assistant_url and config.home_assistant_token),
            "target": config.home_assistant_notify_service if config.home_assistant_url else None,
            "supports_critical_alerts": True,
        },
        {
            "id": "ntfy",
            "name": "ntfy",
            "configured": bool(config.ntfy_url),
            "supports_critical_alerts": True,
        },
        {
            "id": "discord",
            "name": "Discord",
            "configured": bool(config.discord_webhook_url),
            "supports_critical_alerts": False,
        },
        {
            "id": "slack",
            "name": "Slack",
            "configured": bool(config.slack_webhook_url),
            "supports_critical_alerts": False,
        },
        {
            "id": "apprise",
            "name": "Apprise Universal Router",
            "configured": len(apprise_list) > 0,
            "url_count": len(apprise_list),
            "supports_critical_alerts": True,
        },
        {
            "id": "webhook",
            "name": "Generic Webhook",
            "configured": bool(config.alert_webhook_url),
            "supports_critical_alerts": False,
        },
    ]


def dispatch_homelab_alert(
    title: str,
    message: str,
    severity: str = "high",
    metadata: Optional[Dict[str, Any]] = None,
    *,
    only_channel: Optional[str] = None,
    notification_tag: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Send alert notifications to all configured homelab channels
    (Home Assistant, ntfy, Discord, Slack, Apprise universal router, and generic webhook).
    """
    results: List[Dict[str, Any]] = []
    meta = metadata or {}
    is_critical = severity.lower() == "extreme"

    payload = {
        "title": title,
        "message": message,
        "severity": severity,
        "metadata": meta,
    }

    # 1. Home Assistant native REST API (notify service + event bus for automations)
    if only_channel in (None, "home_assistant") and config.home_assistant_url and config.home_assistant_token:
        base_url = config.home_assistant_url.rstrip("/")
        headers = {
            "Authorization": f"Bearer {config.home_assistant_token}",
            "Content-Type": "application/json",
        }
        service_path = config.home_assistant_notify_service.strip().lstrip("/")
        if "." in service_path:
            domain, service = service_path.split(".", 1)
        else:
            domain, service = "notify", service_path or "notify"

        ha_data: Dict[str, Any] = {
            "title": f"🔥 {title}",
            "message": message,
            "data": {
                "tag": notification_tag or "california-climate-alert",
                "channel": "wildfire_alerts",
                "importance": "high" if is_critical else "default",
                "ttl": 0 if is_critical else 3600,
                "priority": "high" if is_critical else "normal",
                "push": {
                    "interruption-level": "critical" if is_critical else "time-sensitive",
                    "sound": {
                        "name": "default",
                        "critical": 1 if is_critical else 0,
                        "volume": 1.0 if is_critical else 0.7,
                    },
                },
            },
        }
        try:
            resp = httpx.post(
                f"{base_url}/api/services/{domain}/{service}",
                json=ha_data,
                headers=headers,
                timeout=6.0,
            )
            # Also fire a custom HA event so automations (lights/speakers) can trigger
            if resp.is_success:
                try:
                    httpx.post(
                        f"{base_url}/api/events/california_climate_alert",
                        json=payload,
                        headers=headers,
                        timeout=3.0,
                    )
                except httpx.HTTPError:
                    logger.logger.warning("Home Assistant event failed after successful notification")
            results.append({
                "channel": "home_assistant",
                "delivered": resp.is_success,
                "status_code": resp.status_code,
            })
        except Exception as exc:
            logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="home_assistant")
            results.append({"channel": "home_assistant", "delivered": False, "error": type(exc).__name__})

    # 2. ntfy (https://ntfy.sh or self-hosted homelab ntfy)
    if only_channel in (None, "ntfy") and config.ntfy_url:
        priority = "5" if is_critical else "4"
        try:
            resp = httpx.post(
                config.ntfy_url,
                content=message.encode("utf-8"),
                headers={
                    "Title": title.replace("\r", " ").replace("\n", " ").encode("ascii", "replace").decode(),
                    "Priority": priority,
                    "Tags": "fire,warning" if severity in ("very_high", "extreme") else "thermometer",
                },
                timeout=5.0,
            )
            results.append({"channel": "ntfy", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="ntfy")
            results.append({"channel": "ntfy", "delivered": False, "error": type(exc).__name__})

    # 3. Discord webhook (rich embed)
    if only_channel in (None, "discord") and config.discord_webhook_url:
        color = 0xDC2626 if is_critical else 0xF97316
        discord_body = {
            "allowed_mentions": {"parse": []},
            "embeds": [
                {
                    "title": f"🔥 {title}",
                    "description": message,
                    "color": color,
                    "fields": [
                        {"name": k, "value": str(v), "inline": True}
                        for k, v in meta.items()
                    ][:12],
                }
            ]
        }
        try:
            resp = httpx.post(config.discord_webhook_url, json=discord_body, timeout=5.0)
            results.append({"channel": "discord", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="discord")
            results.append({"channel": "discord", "delivered": False, "error": type(exc).__name__})

    # 4. Slack Incoming Webhook (Block Kit)
    if only_channel in (None, "slack") and config.slack_webhook_url:
        fields = [
            {"type": "mrkdwn", "text": f"*{k}:*\n{v}"}
            for k, v in list(meta.items())[:8]
        ]
        blocks: List[Dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": f"🔥 {title}"[:150]}},
            {"type": "section", "text": {"type": "mrkdwn", "text": message}},
        ]
        if fields:
            blocks.append({"type": "section", "fields": fields})
        slack_body = {"text": f"{title}: {message}", "blocks": blocks}
        try:
            resp = httpx.post(config.slack_webhook_url, json=slack_body, timeout=5.0)
            results.append({"channel": "slack", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="slack")
            results.append({"channel": "slack", "delivered": False, "error": type(exc).__name__})

    # 5. Apprise Universal Notification Router (Telegram, Pushover, Gotify, Email/SMTP, 80+ services)
    if only_channel in (None, "apprise") and config.apprise_urls:
        urls = [u.strip() for u in config.apprise_urls.split(",") if u.strip()]
        if urls:
            try:
                import apprise  # type: ignore[import-not-found]

                apobj = apprise.Apprise()
                for u in urls:
                    apobj.add(u)
                notify_type = (
                    apprise.NotifyType.FAILURE if is_critical else apprise.NotifyType.WARNING
                )
                body_lines = [message]
                if meta:
                    body_lines.append("")
                    body_lines.extend(f"{k}: {v}" for k, v in meta.items())
                ok = bool(apobj.notify(title=title, body="\n".join(body_lines), notify_type=notify_type))
                results.append({
                    "channel": "apprise",
                    "delivered": ok,
                    "targets": len(urls),
                })
            except ImportError:
                results.append({
                    "channel": "apprise",
                    "delivered": False,
                    "error": "apprise package not installed (pip install apprise)",
                })
            except Exception as exc:
                logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="apprise")
                results.append({"channel": "apprise", "delivered": False, "error": type(exc).__name__})

    # 6. Generic JSON webhook (n8n, Node-RED, custom endpoints)
    if only_channel in (None, "webhook") and config.alert_webhook_url:
        try:
            resp = httpx.post(config.alert_webhook_url, json=payload, timeout=5.0)
            results.append({"channel": "webhook", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.logger.warning("Channel request failed", error=type(exc).__name__, channel="webhook")
            results.append({"channel": "webhook", "delivered": False, "error": type(exc).__name__})

    return results
