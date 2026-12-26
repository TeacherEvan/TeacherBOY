"""Budget Boss LINE account linking bridge.

Issues a short-lived, single-use link code from the Convex prod deployment and
returns it to the webhook so it can be delivered to the requesting user in a
private chat. The shared secret is sent in a header (never in the URL or body)
so it cannot leak through proxy logs.
"""

import logging

import httpx

logger = logging.getLogger(__name__)


def _get_config() -> tuple[str | None, str | None]:
    """Read Convex URL + link secret lazily to avoid an import cycle."""
    settings = __import__("src.config", fromlist=["settings"]).settings
    return (
        getattr(settings, "budgetboss_convex_url", None),
        getattr(settings, "line_bot_link_secret", None),
    )


async def issue_link_challenge(line_user_id: str, timeout_seconds: float = 10.0) -> dict:
    """POST a LINE user id to the bot-authenticated challenge endpoint.

    Returns a dict with ``success`` plus ``code``/``lineUserId``/``expiresAt``
    on success, or ``success=False`` and ``error`` on any failure.
    """
    user_id = (line_user_id or "").strip()
    if not user_id:
        return {"success": False, "error": "Missing LINE user id"}

    convex_url, secret = _get_config()
    if not convex_url or not secret:
        logger.error("BUDGETBOSS_CONVEX_URL or LINE_BOT_LINK_SECRET not configured")
        return {"success": False, "error": "Link service not configured"}

    url = f"{convex_url.rstrip('/')}/api/line/link-challenge"
    headers = {"x-bot-secret": secret, "Content-Type": "application/json"}

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(url, headers=headers, json={"lineUserId": user_id})

        if response.status_code == 200:
            data = response.json()
            code = data.get("code") if isinstance(data, dict) else None
            if not isinstance(code, str) or not code.strip():
                logger.error("Budget Boss link challenge: response missing code")
                return {"success": False, "error": "Invalid challenge response"}
            return {
                "success": True,
                "code": code,
                "lineUserId": data.get("lineUserId"),
                "expiresAt": data.get("expiresAt"),
            }
        if response.status_code == 401:
            logger.error("Budget Boss link challenge: unauthorized (bad bot secret)")
            return {"success": False, "error": "Link service unauthorized"}
        if response.status_code == 404:
            logger.error("Budget Boss link challenge: endpoint not found (deploy needed)")
            return {"success": False, "error": "Link service not deployed"}
        if response.status_code == 503:
            logger.error("Budget Boss link challenge: secret not configured on Convex")
            return {"success": False, "error": "Link service not configured"}
        logger.error(f"Budget Boss link challenge: {response.status_code} {response.text}")
        return {"success": False, "error": f"HTTP {response.status_code}"}
    except httpx.TimeoutException:
        logger.error("Budget Boss link challenge: timeout")
        return {"success": False, "error": "Timeout"}
    except Exception as e:  # noqa: BLE001 - surface transport failures to the caller
        logger.error(f"Budget Boss link challenge: {e}")
        return {"success": False, "error": str(e)}


# Singleton-style module API keeps the webhook import surface minimal.
line_link_service = issue_link_challenge
