"""The only door to Microsoft and Google for the request mailbox.

Each call must fit the fixed list below, or it is not made. Mail services only get GET. There is no
proxy from the environment, no redirect, and no setting that changes a host. Tests give another
transport through the constructor; the list stays the same for them.

An error here is one fixed word. It never holds a text from the service, an address or a token, and
no other exception hangs on it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import ssl
import sys
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlencode

import certifi
import httpx
from townlight_core.connectors import SyncRetryExhausted, with_http_retry

LOGIN_HOST = "login.microsoftonline.com"
GRAPH_HOST = "graph.microsoft.com"
GOOGLE_TOKEN_HOST = "oauth2.googleapis.com"
GMAIL_HOST = "gmail.googleapis.com"

_ALLOWED = {
    ("POST", LOGIN_HOST): re.compile(r"/[A-Za-z0-9.-]+/oauth2/v2\.0/token"),
    ("POST", GOOGLE_TOKEN_HOST): re.compile(r"/(token|revoke)"),
    # A "next page" link of Microsoft can write the same address in another way.
    ("GET", GRAPH_HOST): re.compile(r"/v1\.0/(me|users)[/(].+", re.IGNORECASE),
    ("GET", GMAIL_HOST): re.compile(
        r"/gmail/v1/users/me/(labels|messages|messages/[A-Za-z0-9_-]+)"),
}
CALL_SECONDS = 30
SMALL_ANSWER = 1024 * 1024
LIST_ANSWER = 16 * 1024 * 1024
# So much of a message that is too large is kept: its first lines name the sender and the date.
CUT_ANSWER = 512 * 1024
# Google allows 6,000 units a minute for one person. This stays under it, retries included.
GMAIL_UNITS_PER_SECOND = 90
_GOOGLE_BUSY = {"rateLimitExceeded", "userRateLimitExceeded"}


class MailCallError(Exception):
    """Why a call did not work, in one fixed word."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# The HTTP library writes each address and each answer header to the log. Not for these calls.
_calling: ContextVar[bool] = ContextVar("townlight_mail_call", default=False)


class _Silence(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _calling.get()


for _name in ("httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2",
              "httpcore.proxy", "httpcore.socks"):
    logging.getLogger(_name).addFilter(_Silence())


@dataclass(frozen=True)
class Answer:
    status_code: int
    headers: httpx.Headers = field(repr=False)
    body: bytes = field(repr=False)
    cut: bool = False  # It was larger than allowed; `body` has only the start.

    def json(self) -> dict:
        try:
            data = json.loads(self.body)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


def checked(method: str, address: str) -> httpx.URL:
    """The address, only if this method may go there."""
    try:
        url = httpx.URL(address)
    except (httpx.InvalidURL, TypeError, ValueError):
        url = None
    if url is not None:
        rule = _ALLOWED.get((method, url.host))
        path = url.path
        if (rule is not None and url.scheme == "https" and url.port is None
                and not url.userinfo and not url.fragment
                and rule.fullmatch(path) and ".." not in path.split("/")):
            return url
    raise MailCallError("refused")


def tls_context() -> ssl.SSLContext:
    """The roots that come with the program, and on Windows those of the computer.

    Python's own `load_default_certs` also takes roots from `SSL_CERT_FILE`, so it is not used.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(certifi.where())
    if sys.platform == "win32":
        for root, encoding, trust in ssl.enum_certificates("ROOT"):
            if encoding == "x509_asn" and (
                    trust is True or ssl.Purpose.SERVER_AUTH.oid in trust):
                with contextlib.suppress(ssl.SSLError):
                    context.load_verify_locations(cadata=root)
    return context


def _transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport(verify=tls_context(), trust_env=False)


class MailWeb:
    """Makes the lines to the services. One object for the program, because Google counts the calls."""

    def __init__(
        self, *, transport: Callable[[], httpx.AsyncBaseTransport] = _transport,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._google_free_at = 0.0

    def line(self, seconds: float) -> Line:
        """All calls of one job. After this time no call starts and an open one ends."""
        return Line(self, seconds)

    async def _wait_for_google(self, units: int) -> None:
        now = self._clock()
        start = max(now, self._google_free_at)
        self._google_free_at = start + units / GMAIL_UNITS_PER_SECOND
        if start > now:
            await self._sleep(start - now)


class Line:
    def __init__(self, web: MailWeb, seconds: float) -> None:
        self._web = web
        self._ends = web._clock() + seconds
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> Self:
        self._client = httpx.AsyncClient(
            transport=self._web._transport(), trust_env=False, follow_redirects=False,
            timeout=CALL_SECONDS,
        )
        return self

    async def __aexit__(self, *_error) -> None:
        await self._client.aclose()

    async def get(
        self, address: str, *, token: str, headers: dict[str, str] | None = None,
        limit: int = LIST_ANSWER, units: int = 0,
    ) -> Answer:
        return await self._call(
            "GET", address, {**(headers or {}), "Authorization": f"Bearer {token}"}, None,
            limit=limit, units=units, once=False)

    async def post(self, address: str, form: dict[str, str], *, once: bool) -> Answer:
        return await self._call(
            "POST", address, {"Content-Type": "application/x-www-form-urlencoded"},
            urlencode(form).encode("ascii"), limit=SMALL_ANSWER, units=0, once=once)

    async def _call(self, method, address, headers, content, *, limit, units, once) -> Answer:
        url = checked(method, address)
        left = self._ends - self._web._clock()
        if left <= 0:
            raise MailCallError("time")

        async def action() -> Answer:
            if units:
                await self._web._wait_for_google(units)
            return await self._once(method, url, headers, content, limit)

        # The errors of the library know the request with its token. So each new error is raised
        # outside of the "except", where nothing hangs on it.
        answer, reason = None, ""
        try:
            answer = await asyncio.wait_for(
                with_http_retry(action, bypass_retry=once, sleep=self._web._sleep), left)
        except TimeoutError:
            reason = "time"
        except (SyncRetryExhausted, httpx.ConnectError):
            reason = "no-connection"
        if answer is None:
            raise MailCallError(reason)
        if 300 <= answer.status_code < 400:
            raise MailCallError("refused")
        return answer

    async def _once(self, method, url, headers, content, limit) -> Answer:
        answer = None
        calling = _calling.set(True)
        try:
            request = self._client.build_request(
                method, url, content=content,
                headers={"Accept-Encoding": "identity", "User-Agent": "Townlight", **headers})
            response = await self._client.send(request, stream=True, follow_redirects=False)
            try:
                body, cut = bytearray(), False
                async for part in response.aiter_bytes():
                    body += part
                    if len(body) > limit:
                        cut = True
                        break
                answer = Answer(response.status_code, response.headers,
                                bytes(body[:CUT_ANSWER] if cut else body), cut)
            finally:
                await response.aclose()
        except (httpx.HTTPError, httpx.StreamError, OSError):
            answer = None
        finally:
            _calling.reset(calling)
        if answer is None:
            raise httpx.ConnectError("The service gave no answer.")
        return _busy(answer, url.host)


def _busy(answer: Answer, host: str) -> Answer:
    """Both services have a second way to say "wait". The retry helper only knows 429."""
    status = answer.status_code
    google_busy = status == 403 and host == GMAIL_HOST and google_reason(answer) in _GOOGLE_BUSY
    if google_busy or (status == 503 and answer.headers.get("Retry-After")):
        return Answer(429, answer.headers, answer.body, answer.cut)
    return answer


def google_reason(answer: Answer) -> str:
    error = answer.json().get("error")
    errors = error.get("errors") if isinstance(error, dict) else None
    first = errors[0] if isinstance(errors, list) and errors else None
    reason = first.get("reason") if isinstance(first, dict) else None
    return reason if isinstance(reason, str) else ""
