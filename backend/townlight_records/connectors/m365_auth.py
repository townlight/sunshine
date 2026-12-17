"""Shared Microsoft 365 / Microsoft Graph authentication helpers.

Provides app-only (client credentials) token acquisition with an in-memory
cache shared by the SharePoint and Microsoft 365 mail connectors, plus a small
Graph HTTP client that honours Retry-After via the shared retry helper.

Secrets are never logged or included in error text: every message produced
here is scrubbed of the configured client secret before it leaves the module.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from townlight_records.connectors.retry import RetryExhausted, with_retry

logger = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
TOKEN_URL_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"

# Refresh the token this many seconds before it actually expires.
_EXPIRY_MARGIN_SECONDS = 60


class M365AuthError(RuntimeError):
    """Raised when Microsoft 365 authentication fails."""


@dataclass
class _CachedToken:
    token: str
    expires_at: float  # time.monotonic() value


# Keyed by (tenant_id, client_id, sha256(client_secret)). The raw secret is not
# stored in the cache key.
_TOKEN_CACHE: dict[tuple[str, str, str], _CachedToken] = {}


def clear_token_cache() -> None:
    """Clear the shared token cache (used by tests)."""
    _TOKEN_CACHE.clear()


def _cache_key(tenant_id: str, client_id: str, client_secret: str) -> tuple[str, str, str]:
    secret_digest = hashlib.sha256(client_secret.encode("utf-8")).hexdigest()
    return (tenant_id, client_id, secret_digest)


def _first_line(text: str, limit: int = 300) -> str:
    line = (text or "").strip().splitlines()[0] if text and text.strip() else ""
    return line[:limit]


class M365TokenProvider:
    """Fetch and cache an app-only Microsoft Graph access token."""

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        *,
        timeout: float = 30.0,
    ) -> None:
        if not tenant_id or not client_id or not client_secret:
            raise M365AuthError(
                "Microsoft 365 configuration is incomplete: tenant_id, client_id "
                "and client_secret are all required"
            )
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self._timeout = timeout
        self._key = _cache_key(tenant_id, client_id, client_secret)

    @property
    def token_url(self) -> str:
        return TOKEN_URL_TEMPLATE.format(tenant_id=self.tenant_id)

    def scrub(self, text: Any) -> str:
        """Remove the client secret from a message before logging or raising it."""
        message = str(text)
        if self.client_secret:
            message = message.replace(self.client_secret, "[REDACTED]")
        return message

    def invalidate(self) -> None:
        """Drop any cached token for these credentials."""
        _TOKEN_CACHE.pop(self._key, None)

    def _cached_token(self) -> str | None:
        entry = _TOKEN_CACHE.get(self._key)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            _TOKEN_CACHE.pop(self._key, None)
            return None
        return entry.token

    async def get_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid access token, fetching a new one when needed."""
        if not force_refresh:
            cached = self._cached_token()
            if cached:
                return cached

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    self.token_url,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "scope": GRAPH_SCOPE,
                    },
                )
        except httpx.HTTPError as exc:
            raise M365AuthError(
                self.scrub(
                    f"Microsoft 365 token request failed for tenant "
                    f"'{self.tenant_id}': {type(exc).__name__}"
                )
            ) from exc

        if response.status_code >= 400:
            error, description = _token_error_details(response)
            detail = f" ({error})" if error else ""
            hint = (
                " Check the tenant ID, client ID and client secret, and confirm "
                "that admin consent has been granted."
            )
            description_text = f": {description}" if description else "."
            raise M365AuthError(
                self.scrub(
                    f"Microsoft 365 authentication failed for tenant "
                    f"'{self.tenant_id}'{detail}{description_text}{hint}"
                )
            )

        try:
            payload = response.json()
            token = payload["access_token"]
            expires_in = int(payload.get("expires_in", 3600))
        except (ValueError, KeyError, TypeError) as exc:
            raise M365AuthError(
                f"Microsoft 365 token endpoint returned an unexpected response "
                f"(HTTP {response.status_code})"
            ) from exc

        lifetime = max(0, expires_in - _EXPIRY_MARGIN_SECONDS)
        _TOKEN_CACHE[self._key] = _CachedToken(
            token=token,
            expires_at=time.monotonic() + lifetime,
        )
        logger.info("Acquired Microsoft 365 access token for tenant %s", self.tenant_id)
        return token


def _token_error_details(response: httpx.Response) -> tuple[str, str]:
    """Extract (error, description) from an Entra ID token error response."""
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}", _first_line(response.text)
    if not isinstance(payload, dict):
        return f"HTTP {response.status_code}", ""
    error = str(payload.get("error") or f"HTTP {response.status_code}")
    description = _first_line(str(payload.get("error_description") or ""))
    return error, description


def graph_error_message(response: httpx.Response, *, scrub=None) -> str:
    """Build a clear, scrubbed error message from a Graph error response."""
    status = response.status_code
    code = ""
    detail = ""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or "")
            detail = _first_line(str(error.get("message") or ""))
        elif error:
            code = str(error)
            detail = _first_line(str(payload.get("error_description") or ""))
    if not detail:
        detail = _first_line(response.text)
    message = f"Microsoft Graph request failed (HTTP {status})"
    if code:
        message += f" [{code}]"
    if detail:
        message += f": {detail}"
    if scrub is not None:
        message = scrub(message)
    return message


class GraphClient:
    """Minimal async Microsoft Graph client with retry and 401 refresh."""

    def __init__(self, tokens: M365TokenProvider, *, timeout: float = 30.0) -> None:
        self._tokens = tokens
        self._client = httpx.AsyncClient(timeout=timeout, follow_redirects=True)

    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        bypass_retry: bool = False,
    ) -> httpx.Response:
        full_url = url if url.startswith("https://") else f"{GRAPH_BASE_URL}{url}"
        token = await self._tokens.get_token()

        async def _action() -> httpx.Response:
            request_headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                **(headers or {}),
            }
            return await self._client.get(full_url, headers=request_headers, params=params)

        try:
            response = await with_retry(_action, bypass_retry=bypass_retry)
            if response.status_code == 401:
                logger.info("Microsoft Graph returned 401; refreshing access token")
                token = await self._tokens.get_token(force_refresh=True)
                response = await with_retry(_action, bypass_retry=bypass_retry)
        except RetryExhausted as exc:
            raise RuntimeError(
                self._tokens.scrub(f"Microsoft Graph request to {full_url} failed: {exc}")
            ) from exc
        return response

    def close(self) -> None:
        """httpx.AsyncClient is GC-safe; aclose() requires an async context."""
