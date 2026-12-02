"""
Homelab webhook alerting for California fire danger & Red Flag Warnings.
Supports ntfy.sh (or self-hosted ntfy), Discord webhooks, Home Assistant,
and generic JSON webhooks — zero paid services required.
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


def dispatch_homelab_alert(
    title: str,
    message: str,
    severity: str = "high",
    metadata: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Send alert notifications to all configured free homelab webhook channels
    (ntfy, Discord, or generic JSON webhook / Home Assistant).
    """
    results: List[Dict[str, Any]] = []
    payload = {
        "title": title,
        "message": message,
        "severity": severity,
        "metadata": metadata or {},
    }

    # 1. ntfy (https://ntfy.sh or self-hosted homelab ntfy)
    if config.ntfy_url:
        priority = "5" if severity == "extreme" else "4"
        try:
            resp = httpx.post(
                config.ntfy_url,
                content=message.encode("utf-8"),
                headers={
                    "Title": title,
                    "Priority": priority,
                    "Tags": "fire,warning" if severity in ("very_high", "extreme") else "thermometer",
                },
                timeout=5.0,
            )
            results.append({"channel": "ntfy", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.log_error(exc, {"channel": "ntfy"})
            results.append({"channel": "ntfy", "delivered": False, "error": str(exc)})

    # 2. Discord webhook
    if config.discord_webhook_url:
        color = 0xDC2626 if severity == "extreme" else 0xF97316
        discord_body = {
            "embeds": [
                {
                    "title": f"🔥 {title}",
                    "description": message,
                    "color": color,
                    "fields": [
                        {"name": k, "value": str(v), "inline": True}
                        for k, v in (metadata or {}).items()
                    ][:12],
                }
            ]
        }
        try:
            resp = httpx.post(config.discord_webhook_url, json=discord_body, timeout=5.0)
            results.append({"channel": "discord", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.log_error(exc, {"channel": "discord"})
            results.append({"channel": "discord", "delivered": False, "error": str(exc)})

    # 3. Generic JSON webhook (Home Assistant, Gotify bridge, n8n, Node-RED)
    if config.alert_webhook_url:
        try:
            resp = httpx.post(config.alert_webhook_url, json=payload, timeout=5.0)
            results.append({"channel": "webhook", "delivered": resp.is_success, "status_code": resp.status_code})
        except Exception as exc:
            logger.log_error(exc, {"channel": "webhook"})
            results.append({"channel": "webhook", "delivered": False, "error": str(exc)})

    return results
