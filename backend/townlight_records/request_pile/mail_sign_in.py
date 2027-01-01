"""Sign in with Microsoft or Google for the request mailbox. Read only.

The normal web browser does the sign-in, so Townlight never sees the password. The browser comes back
to a listener on this computer. Everything until **Use this mailbox** is only in memory. After that
the refresh token is in the database, encrypted.

An error here is one fixed word. No text from Microsoft or Google is shown, saved or logged.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import html
import logging
import re
import secrets
import socket
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

import townlight_records.database
from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request_pile import RequestImport
from townlight_records.request_pile import mailbox, service
from townlight_records.request_pile.importing import effective_timezone, mailbox_key
from townlight_records.request_pile.mail_web import Answer, Line, MailCallError, MailWeb
from townlight_records.request_pile.queries import get_settings_row, pile_lock, town_iso
from townlight_records.request_pile.town_time import town_zone
from townlight_records.security.at_rest import (
    AtRestDecryptionError,
    decrypt_json,
    encrypt_json,
)

logger = logging.getLogger(__name__)

BROWSER_SECONDS = 600
READY_SECONDS = 600
TOKEN_SECONDS = 90
FIRST_DAYS = 30
PATH = "/townlight-mail"
NAMES = {"microsoft": "Microsoft", "google": "Google"}

_GRAPH = "https://graph.microsoft.com/"
_GMAIL_READ = "https://www.googleapis.com/auth/gmail.readonly"
_GOOGLE_EMAIL = "https://www.googleapis.com/auth/userinfo.email"

_GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_ADDRESS = re.compile(r"[A-Za-z0-9._%+'&=~-]{1,64}@[A-Za-z0-9.-]{1,253}")
_GOOGLE_CLIENT = re.compile(r"[A-Za-z0-9-]{5,200}\.apps\.googleusercontent\.com")
_SECRET = re.compile(r"[\x21-\x7e]{1,200}")
# "The person must agree first", as Microsoft numbers it. Only a hint for a better sentence.
_APPROVAL = re.compile(r"AADSTS(65001|65004|90094)\b")


def _ascii_alnum(char: str) -> bool:
    return "a" <= char <= "z" or "0" <= char <= "9"


def _is_domain(text: str) -> bool:
    """A DNS name such as town.example, checked without a backtracking pattern."""
    if not 4 <= len(text) <= 253:
        return False
    labels = text.lower().split(".")
    if len(labels) < 2:
        return False
    *names, last = labels
    if not 2 <= len(last) <= 63 or not ("a" <= last[0] <= "z"):
        return False
    for label in (*names, last):
        if (not 1 <= len(label) <= 63 or not _ascii_alnum(label[0])
                or not _ascii_alnum(label[-1])
                or any(not _ascii_alnum(char) and char != "-" for char in label)):
            return False
    return True

NOT_FINISHED = "The sign-in was not finished. Nothing was changed."
CHANGED = "The settings were changed by someone else. Reload and try again."


def text_for(reason: str, box) -> str:
    """The sentence for the clerk. It says what to do."""
    name = NAMES[box.kind]
    google = box.kind == "google"
    if reason == "approval":
        return ("Microsoft needs your administrator's approval. Ask them to do step 6, then sign "
                "in again.")
    if reason == "blocked":
        if google:
            return ("Your Google administrator does not allow this app yet. Give them the step "
                    "'Trust internal apps'.")
        return text_for("approval", box)
    if reason == "too-wide":
        right = ("the permission to read mail" if google else
                 "Mail.Read.Shared" if box.shared else "Mail.Read")
        return ("This app can do more than read mail, so Townlight did not use it. Ask your "
                f"administrator to leave only {right}.")
    if reason == "no-read":
        return (f"{name} did not give Townlight the permission to read mail. Sign in again and "
                "allow it.")
    if reason == "registration":
        return (f"{name} did not accept the app registration. Ask your administrator to check it, "
                "then sign in again.")
    if reason == "ended":
        return ("The sign-in has ended. This happens after a password change or a long break. "
                "Choose Sign in again. No request was lost.")
    if reason == "no-access":
        return (f"This account cannot open {box.address}. Ask your administrator for access to "
                "it.")
    if reason in ("no-connection", "time"):
        return f"Townlight could not reach {name}. Try again later."
    if reason == "folder":
        return f"Townlight did not find the folder {box.folder} in this mailbox. Check its name."
    if reason == "limit":
        return "There is too much mail since that date. Choose a later date."
    if reason in ("cancelled", "timed-out", "declined"):
        return NOT_FINISHED
    return f"Townlight did not understand the answer from {name}. Try again later."


def wrong_account(who: str, box) -> str:
    text = f"You signed in as {who}, but the mailbox is {box.address}. Sign in with that account"
    return f"{text}." if box.kind == "google" else f"{text}, or tick the shared mailbox box."


@dataclass(frozen=True)
class Box:
    """What a person typed: which mailbox, and which app registration of the town."""

    kind: str
    client_id: str
    tenant_id: str
    address: str
    shared: bool
    folder: str
    read_from: date
    since: datetime  # The start of that day in the town.

    @classmethod
    def of(cls, settings) -> Box:
        return cls(
            kind=settings.mailbox_kind, client_id=settings.mailbox_client_id or "",
            tenant_id=settings.mailbox_tenant_id or "", address=settings.mailbox_address or "",
            shared=bool(settings.mailbox_shared), folder=settings.mailbox_folder or "",
            read_from=settings.mailbox_read_from,
            since=day_start(settings.mailbox_read_from, settings),
        )


@dataclass(frozen=True)
class Grant:
    """What is saved encrypted."""

    refresh_token: str = field(repr=False)
    client_secret: str = field(default="", repr=False)

    def encrypted(self) -> dict:
        return encrypt_json(
            {"refresh_token": self.refresh_token, "client_secret": self.client_secret})


def saved_grant(settings) -> Grant | None:
    if not settings.mailbox_token:
        return None
    try:
        data = decrypt_json(settings.mailbox_token)
        return Grant(str(data["refresh_token"]), str(data.get("client_secret") or ""))
    except (AtRestDecryptionError, KeyError, AttributeError):
        return None


def day_start(day: date, settings) -> datetime:
    zone = town_zone(effective_timezone(settings))
    return datetime(day.year, day.month, day.day, tzinfo=zone)


def town_today(settings) -> date:
    return datetime.now(town_zone(effective_timezone(settings))).date()


# --- Tokens -------------------------------------------------------------------------------------


def _token_address(box: Box) -> str:
    if box.kind == "google":
        return "https://oauth2.googleapis.com/token"
    return f"https://login.microsoftonline.com/{box.tenant_id}/oauth2/v2.0/token"


def _asked_scopes(box: Box) -> str:
    if box.kind == "google":
        return f"openid email {_GMAIL_READ}"
    read = "Mail.Read.Shared" if box.shared else "Mail.Read"
    return f"openid profile offline_access {_GRAPH}{read}"


def check_scopes(granted: object, box: Box) -> None:
    """The permission to read must be there, and nothing outside of the short list."""
    scopes = set(granted.split()) if isinstance(granted, str) else set()
    if box.kind == "google":
        read, others = _GMAIL_READ, {"openid", "email", _GOOGLE_EMAIL}
    else:
        # Microsoft writes the same permission with or without the address of Graph.
        scopes = {scope.lower().removeprefix(_GRAPH) for scope in scopes}
        read = "mail.read.shared" if box.shared else "mail.read"
        others = {"user.read", "openid", "profile", "email", "offline_access"}
    if scopes - others - {read}:
        raise MailCallError("too-wide")
    if read not in scopes:
        raise MailCallError("no-read")


def _token_problem(answer: Answer, *, signing_in: bool) -> str:
    if answer.status_code >= 500 or answer.status_code == 429:
        return "no-connection"
    error = answer.json().get("error")
    if error == "admin_policy_enforced":
        return "blocked"
    if not signing_in:
        return "ended" if error in (
            "invalid_grant", "interaction_required", "consent_required", "login_required",
            "invalid_client", "unauthorized_client", "deleted_client") else "bad-answer"
    codes = answer.json().get("error_codes")
    if error == "consent_required" or (
            isinstance(codes, list) and {65001, 65004, 90094}.intersection(
                code for code in codes if isinstance(code, int))):
        return "approval"
    if error in ("invalid_grant", "interaction_required"):
        return "declined"
    if error in ("invalid_client", "unauthorized_client", "deleted_client"):
        return "registration"
    return "bad-answer"


async def _ask_token(line: Line, box: Box, form: dict[str, str], *, signing_in: bool) -> dict:
    # A code works only once, so its call is not made a second time.
    answer = await line.post(_token_address(box), form, once=signing_in)
    data = answer.json()
    if answer.status_code != 200:
        raise MailCallError(_token_problem(answer, signing_in=signing_in))
    if not isinstance(data.get("access_token"), str) or not data["access_token"]:
        raise MailCallError("bad-answer")
    # Microsoft and the standard may leave the scope out of a renewal when it is the same.
    if signing_in or "scope" in data:
        check_scopes(data.get("scope"), box)
    return data


async def renew(line: Line, box: Box, grant: Grant) -> tuple[str, Grant]:
    """A new access token, and what must be saved from now on."""
    form = {"client_id": box.client_id, "grant_type": "refresh_token",
            "refresh_token": grant.refresh_token}
    if box.kind == "microsoft":
        form["scope"] = _asked_scopes(box)
    if grant.client_secret:
        form["client_secret"] = grant.client_secret
    data = await _ask_token(line, box, form, signing_in=False)
    newer = data.get("refresh_token")
    if isinstance(newer, str) and newer:
        grant = Grant(newer, grant.client_secret)
    return data["access_token"], grant


async def keep_newer(session: AsyncSession, old: Grant, new: Grant) -> None:
    """Save a changed refresh token at once, unless somebody signed in or forgot it meanwhile."""
    if new == old:
        return
    await pile_lock(session)
    settings = await get_settings_row(session)
    if saved_grant(settings) == old:
        settings.mailbox_token = new.encrypted()
    await session.commit()


def account_name(id_token: object, box: Box, nonce: str) -> str:
    """Who signed in. The token must be for this app and this sign-in, and still good.

    Its signature is not checked: Townlight got it straight from the token address over a checked TLS
    connection, not from the browser (OpenID Connect Core 3.1.3.7, point 6). The name is only shown
    and compared with the typed address. What the account may read is decided by Microsoft or Google.
    """
    claims = None
    with contextlib.suppress(jwt.PyJWTError, ValueError, TypeError):
        claims = jwt.decode(id_token, options={"verify_signature": False})
    if not isinstance(claims, dict):
        raise MailCallError("bad-answer")
    if box.kind == "google":
        issuer_fits = claims.get("iss") in ("https://accounts.google.com", "accounts.google.com")
        who = claims.get("email") if claims.get("email_verified") is True else None
    else:
        tenant = str(claims.get("tid") or "")
        # A town can type its domain. Then the token names the number of that tenant.
        issuer_fits = (
            _GUID.fullmatch(tenant) is not None
            and claims.get("iss") == f"https://login.microsoftonline.com/{tenant}/v2.0"
            and (_GUID.fullmatch(box.tenant_id) is None
                 or tenant.lower() == box.tenant_id.lower()))
        who = claims.get("preferred_username")
    until = claims.get("exp")
    good = (
        issuer_fits
        and str(claims.get("aud") or "").lower() == box.client_id.lower()
        and isinstance(until, (int, float)) and until > datetime.now(UTC).timestamp()
        and hmac.compare_digest(str(claims.get("nonce") or "").encode(), nonce.encode())
        and isinstance(who, str) and _ADDRESS.fullmatch(who) is not None)
    if not good:
        raise MailCallError("bad-answer")
    return who


# --- One sign-in --------------------------------------------------------------------------------


@dataclass
class SignIn:
    box: Box
    actor_id: uuid.UUID
    actor_name: str
    native_role: str
    before: tuple  # The mailbox settings at the start.
    ends_at: datetime
    timezone: str
    client_secret: str = field(repr=False)
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(64), repr=False)
    redirect: str = ""
    step: str = "waiting"
    reason: str = ""
    message: str = ""
    signed_in_as: str = ""
    grant: Grant | None = field(default=None, repr=False)
    task: asyncio.Task | None = field(default=None, repr=False)

    def open_url(self) -> str:
        """The address for the browser. It goes to the app and nowhere else."""
        digest = hashlib.sha256(self.verifier.encode("ascii")).digest()
        query = {
            "client_id": self.box.client_id, "response_type": "code",
            "redirect_uri": self.redirect, "scope": _asked_scopes(self.box),
            "state": self.state, "nonce": self.nonce,
            "code_challenge": base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
            "code_challenge_method": "S256", "prompt": "select_account",
        }
        if not self.box.shared:
            query["login_hint"] = self.box.address
        if self.box.kind == "google":
            return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(query)}"
        query["response_mode"] = "query"
        return (f"https://login.microsoftonline.com/{self.box.tenant_id}/oauth2/v2.0/authorize?"
                f"{urlencode(query)}")

    def view(self) -> dict:
        return {
            "id": str(self.id), "state": self.step, "signed_in_as": self.signed_in_as,
            "message": self.message, "ends_at": town_iso(self.ends_at, self.timezone),
        }

    def finish(self, step: str, reason: str = "", message: str = "") -> None:
        self.step, self.reason, self.message = step, reason, message
        self.state = self.nonce = self.verifier = self.client_secret = ""
        if step != "ready":
            self.grant = None


def _page(text: str, status: str) -> bytes:
    body = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Townlight</title>'
            f"</head><body><p>{html.escape(text)}</p></body></html>").encode()
    return (
        f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
        "Content-Security-Policy: default-src 'none'; frame-ancestors 'none'\r\n"
        "Referrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\n"
        "Connection: close\r\n\r\n").encode("ascii") + body


def _answer_in(head: bytes, sign_in: SignIn, port: int) -> dict[str, str] | None:
    """The answer of Microsoft or Google out of one browser call, or None for each other call."""
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ")
    hosts = [line.split(":", 1)[1].strip().lower() for line in lines[1:]
             if line.lower().startswith("host:")]
    if (len(parts) != 3 or parts[0] != "GET"
            or hosts not in ([f"localhost:{port}"], [f"127.0.0.1:{port}"])):
        return None
    try:
        target = urlsplit(parts[1])
        query = parse_qs(target.query, keep_blank_values=True, max_num_fields=50)
    except ValueError:
        return None
    if target.path != PATH or target.scheme or target.netloc:
        return None
    one = {name: values[0] for name, values in query.items() if len(values) == 1}
    if not sign_in.state or not hmac.compare_digest(
            one.get("state", "").encode(), sign_in.state.encode()):
        return None
    if bool(one.get("code")) == bool(one.get("error")):
        return None
    return one


def _listen() -> socket.socket:
    """A free port, only on this computer. No other program can take the same one."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 0))
        listener.setblocking(False)
    except OSError:
        listener.close()
        raise
    return listener


def _browser_problem(answer: dict[str, str], box: Box) -> str:
    error = answer["error"]
    if box.kind == "google":
        return {"access_denied": "declined", "admin_policy_enforced": "blocked",
                "org_internal": "registration",
                "unauthorized_client": "registration"}.get(error, "bad-answer")
    if error == "consent_required" or _APPROVAL.search(answer.get("error_description", "")):
        return "approval"
    return {"access_denied": "declined", "unauthorized_client": "registration",
            "invalid_resource": "registration", "server_error": "no-connection",
            "temporarily_unavailable": "no-connection"}.get(error, "bad-answer")


async def _wait_for_browser(sign_in: SignIn, listener: socket.socket) -> dict[str, str]:
    """Take one good call. The listener closes after it, after 10 minutes, or with the program."""
    port = listener.getsockname()[1]
    arrived: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()
    calls: set[asyncio.Task] = set()
    answered: asyncio.Task | None = None

    async def one_call(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal answered
        task = asyncio.current_task()
        calls.add(task)
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            answer = None if arrived.done() else _answer_in(head, sign_in, port)
            if answer is not None:
                answered = task
                arrived.set_result(answer)
                page = _page("You can close this page and go back to Townlight.", "200 OK")
            else:
                page = _page("This page is not for an open sign-in.", "400 Bad Request")
            writer.write(page)
            await asyncio.wait_for(writer.drain(), 5)
        except (OSError, TimeoutError, EOFError, asyncio.LimitOverrunError):
            pass
        finally:
            calls.discard(task)
            with contextlib.suppress(OSError):
                writer.close()

    server = await asyncio.start_server(one_call, sock=listener, limit=16 * 1024)
    try:
        return await asyncio.wait_for(asyncio.shield(arrived), BROWSER_SECONDS)
    finally:
        server.close()
        if answered is not None:
            # The browser gets its whole page. Each other open call ends.
            await asyncio.wait({answered}, timeout=5)
        for call in list(calls):
            call.cancel()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(server.wait_closed(), 5)


class SignInDesk:
    """One sign-in at a time, only in the memory of this program."""

    def __init__(self, web: MailWeb | None = None) -> None:
        self.web = web or MailWeb()
        self._now: SignIn | None = None

    # -- For the routes --------------------------------------------------------------------------

    async def start(self, session: AsyncSession, data, *, actor, native_role: str) -> dict:
        settings = await get_settings_row(session)
        box, secret = _typed(data, settings)
        busy = self._now
        if busy is not None and busy.step != "failed" and busy.actor_id != actor.id:
            raise service.ConflictError(
                f"{busy.actor_name or 'Another person'} is signing in now. Try again in a few "
                "minutes.")
        # From here to the task nothing waits, so two calls cannot both start one.
        listener = _listen()
        was_open = busy is not None and busy.step != "failed"
        self._drop()
        host = "127.0.0.1" if box.kind == "google" else "localhost"
        sign_in = SignIn(
            box=box, actor_id=actor.id, actor_name=actor.full_name, native_role=native_role,
            before=_mailbox_now(settings), timezone=effective_timezone(settings),
            ends_at=datetime.now(UTC) + timedelta(seconds=BROWSER_SECONDS), client_secret=secret,
            redirect=f"http://{host}:{listener.getsockname()[1]}{PATH}")
        address = sign_in.open_url()
        listener.listen(8)
        sign_in.task = asyncio.create_task(self._work(sign_in, listener))
        sign_in.task.add_done_callback(lambda _task: listener.close())
        self._now = sign_in
        if was_open:
            await _write_failure(session, busy, "cancelled")
        return {"id": str(sign_in.id), "open_url": address,
                "ends_at": town_iso(sign_in.ends_at, sign_in.timezone)}

    def find(self, sign_in_id: uuid.UUID, actor) -> SignIn:
        found = self._now
        if found is None or found.id != sign_in_id or found.actor_id != actor.id:
            raise service.NotFoundError("This sign-in is not open any more. Sign in again.")
        return found

    async def cancel(self, session: AsyncSession, sign_in_id: uuid.UUID, *, actor) -> dict:
        found = self.find(sign_in_id, actor)
        was_open = found.step != "failed"
        self._drop()
        if was_open:
            await _write_failure(session, found, "cancelled")
        return {}

    async def use(
        self, session: AsyncSession, sign_in_id: uuid.UUID, version: int, *, actor,
        native_role: str,
    ) -> dict:
        self.find(sign_in_id, actor)
        await pile_lock(session)
        settings = await get_settings_row(session)
        found = self.find(sign_in_id, actor)  # A second press waited for the lock.
        if found.step != "ready" or found.grant is None:
            raise ValueError(found.message or "The sign-in is not finished yet.")
        if int(version) != settings.version or _mailbox_now(settings) != found.before:
            raise service.ConflictError(CHANGED)
        old = mailbox.mailbox_view(settings)
        await _save(session, settings, found, actor)
        new = mailbox.mailbox_view(settings)
        await write_audit_log(
            session=session, action="request-pile-mailbox-sign-in",
            resource_type="request_pile_settings", resource_id=str(settings.id), user_id=actor.id,
            details={**_details(found), "account": found.signed_in_as, "old": old, "new": new,
                     "native_role": native_role}, commit=False)
        await session.commit()
        if self._now is found:
            self._drop()
        return new

    async def stop(self) -> None:
        """For the end of the program. It is safe to call it twice."""
        task = self._now.task if self._now else None
        self._drop()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    # -- Inside ----------------------------------------------------------------------------------

    def _drop(self) -> None:
        found, self._now = self._now, None
        if found is not None:
            found.finish("failed", "cancelled", NOT_FINISHED)
            if found.task is not None:
                found.task.cancel()

    async def _work(self, sign_in: SignIn, listener: socket.socket) -> None:
        reason, message = "", ""
        try:
            message = await self._sign_in(sign_in, listener)
            reason = "wrong-account" if message else ""
        except TimeoutError:
            reason = "timed-out"
        except MailCallError as error:
            reason = error.reason
        except Exception as error:  # noqa: BLE001
            # Only the kind of the error. Its text could hold a part of an answer.
            logger.warning("The mailbox sign-in stopped: %s", type(error).__name__)
            reason = "bad-answer"
        if reason:
            # Revoke the grant and clear the one-time secrets first, so an expired or failed
            # sign-in can never be used while the audit write below waits for the audit lock.
            # Then write the audit row before the failed state becomes visible, so a reader
            # that sees "failed" can rely on the audit entry already being committed.
            sign_in.grant = None
            sign_in.message = NOT_FINISHED
            sign_in.reason = reason
            await self._note_failure(sign_in)
            sign_in.finish("failed", reason, message or text_for(reason, sign_in.box))
            return
        await asyncio.sleep(READY_SECONDS)
        # The sign-in expired. Revoke the grant and clear the one-time secrets before the
        # audit write, which can wait for the audit lock, so the token cannot be used in between.
        sign_in.grant = None
        sign_in.message = NOT_FINISHED
        sign_in.reason = "timed-out"
        await self._note_failure(sign_in)
        sign_in.finish("failed", "timed-out", NOT_FINISHED)

    async def _sign_in(self, sign_in: SignIn, listener: socket.socket) -> str:
        """Empty when the account is right, else the sentence about the wrong account."""
        box = sign_in.box
        answer = await _wait_for_browser(sign_in, listener)
        if "error" in answer:
            raise MailCallError(_browser_problem(answer, box))
        form = {"client_id": box.client_id, "grant_type": "authorization_code",
                "code": answer["code"], "redirect_uri": sign_in.redirect,
                "code_verifier": sign_in.verifier}
        if box.kind == "microsoft":
            form["scope"] = _asked_scopes(box)
        if sign_in.client_secret:
            form["client_secret"] = sign_in.client_secret
        async with self.web.line(TOKEN_SECONDS) as line:
            data = await _ask_token(line, box, form, signing_in=True)
        who = account_name(data.get("id_token"), box, sign_in.nonce)
        if not box.shared and who.casefold() != box.address.casefold():
            return wrong_account(who, box)
        refresh = data.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise MailCallError("bad-answer")
        sign_in.grant = Grant(refresh, sign_in.client_secret)
        sign_in.signed_in_as = who
        sign_in.ends_at = datetime.now(UTC) + timedelta(seconds=READY_SECONDS)
        sign_in.finish("ready", message=(
            f"You signed in as {who}. Townlight will read the folder {box.folder}."
            if not box.shared else
            f"You signed in as {who}. Townlight will read the folder {box.folder} of "
            f"{box.address}."))
        return ""

    async def _note_failure(self, sign_in: SignIn) -> None:
        try:
            async with townlight_records.database.async_session_maker() as session:
                await _write_failure(session, sign_in, sign_in.reason)
                await session.commit()
        except Exception as error:  # noqa: BLE001
            logger.warning("A failed mailbox sign-in was not noted: %s", type(error).__name__)


def _details(sign_in: SignIn) -> dict:
    box = sign_in.box
    return {"kind": box.kind, "address": box.address, "shared": box.shared, "folder": box.folder}


async def _write_failure(session: AsyncSession, sign_in: SignIn, reason: str) -> None:
    await write_audit_log(
        session=session, action="request-pile-mailbox-sign-in-failed",
        resource_type="request_pile_settings", user_id=sign_in.actor_id,
        details={**_details(sign_in), "reason": reason, "native_role": sign_in.native_role},
        commit=False)


def _mailbox_now(settings) -> tuple:
    return (
        settings.mailbox_kind, settings.mailbox_host, settings.mailbox_port,
        settings.mailbox_username, settings.mailbox_folder, settings.mailbox_address,
        settings.mailbox_shared, settings.mailbox_signed_in_at,
        bool(settings.mailbox_token), bool(settings.mailbox_password))


def _typed(data, settings) -> tuple[Box, str]:
    """What the person typed, checked, and the client secret for Google."""
    client_id, tenant_id = data.client_id.strip(), (data.tenant_id or "").strip()
    address, folder = data.address.strip(), data.folder.strip()
    secret = (data.client_secret or "").strip()
    if data.kind == "microsoft":
        if not _GUID.fullmatch(client_id):
            raise ValueError("The application (client) ID is not right. Copy it again from "
                             "Microsoft.")
        if not (_GUID.fullmatch(tenant_id) or _is_domain(tenant_id)):
            raise ValueError("The directory (tenant) ID is not right. Copy it again from "
                             "Microsoft.")
        if secret:
            raise ValueError("Microsoft needs no client secret here. Leave it out.")
    else:
        if not _GOOGLE_CLIENT.fullmatch(client_id):
            raise ValueError("The client ID is not right. Copy it again from Google.")
        if tenant_id or data.shared:
            raise ValueError("A shared mailbox and a directory ID are only for Microsoft 365.")
        if secret and not _SECRET.fullmatch(secret):
            raise ValueError("The client secret is not right. Copy it again from Google.")
        if not secret and settings.mailbox_kind == "google" and (
                settings.mailbox_client_id == client_id):
            # The app cannot show a saved secret, so an empty field means the saved one.
            saved = saved_grant(settings)
            secret = saved.client_secret if saved else ""
    if not _ADDRESS.fullmatch(address):
        raise ValueError("Enter the full email address of the mailbox.")
    if not folder or any(ord(char) < 32 for char in folder):
        raise ValueError("Enter the folder.")
    today = town_today(settings)
    read_from = data.read_from
    if read_from is None:
        same = settings.mailbox_address and mailbox_key(
            settings.mailbox_kind, settings.mailbox_address, settings.mailbox_folder or ""
        ) == mailbox_key(data.kind, address, folder)
        read_from = (settings.mailbox_read_from if same else None) or (
            today - timedelta(days=FIRST_DAYS))
    if not date(2000, 1, 1) <= read_from <= today:
        raise ValueError("Choose a day from the year 2000 until today.")
    return Box(
        kind=data.kind, client_id=client_id, tenant_id=tenant_id, address=address,
        shared=bool(data.shared), folder=folder, read_from=read_from,
        since=day_start(read_from, settings)), secret


async def _save(session: AsyncSession, settings, sign_in: SignIn, actor) -> None:
    box, now = sign_in.box, datetime.now(UTC)
    settings.mailbox_kind = box.kind
    settings.mailbox_client_id = box.client_id
    settings.mailbox_tenant_id = box.tenant_id or None
    settings.mailbox_address = box.address
    settings.mailbox_shared = box.shared
    settings.mailbox_folder = box.folder
    settings.mailbox_read_from = box.read_from
    settings.mailbox_signed_in_as = sign_in.signed_in_as
    settings.mailbox_signed_in_at = now
    settings.mailbox_token = sign_in.grant.encrypted()
    # The password of a mail server has no use any more, so it does not stay.
    settings.mailbox_host = settings.mailbox_port = settings.mailbox_username = None
    settings.mailbox_password = None
    settings.mailbox_uidvalidity = settings.mailbox_last_uid = None
    settings.mailbox_last_problem = None
    settings.updated_by = actor.id
    settings.updated_at = now
    # The person chose the day. An older preview must not move it past mail that it does not hold.
    await session.execute(
        update(RequestImport).where(RequestImport.state == "preview")
        .values(mailbox_next_read_from=None))
    await session.flush()


async def forget(session: AsyncSession, web: MailWeb, *, actor, native_role: str) -> dict:
    """Remove the login. The token leaves the database first; only then Google is told."""
    await pile_lock(session)
    settings = await get_settings_row(session)
    if settings.mailbox_kind == "imap":
        return await mailbox.forget_mailbox(
            session, settings, actor=actor, native_role=native_role)
    kind, had_token, grant = settings.mailbox_kind, bool(settings.mailbox_token), saved_grant(settings)
    old = mailbox.mailbox_view(settings)
    settings.mailbox_token = None
    settings.mailbox_signed_in_as = settings.mailbox_signed_in_at = None
    settings.mailbox_last_problem = None
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    new = mailbox.mailbox_view(settings)
    await write_audit_log(
        session=session, action="request-pile-forget-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={"old": old, "new": new, "kind": kind, "native_role": native_role}, commit=False)
    await session.commit()
    message = "Sign-in forgotten on this PC. No mail was changed."
    if kind == "microsoft":
        message += (" To remove Townlight's permission at Microsoft too, ask your administrator to "
                    "delete the app registration.")
    elif had_token:
        told = False
        if grant is not None:
            with contextlib.suppress(MailCallError):
                async with web.line(30) as line:
                    answer = await line.post(
                        "https://oauth2.googleapis.com/revoke", {"token": grant.refresh_token},
                        once=True)
                    told = answer.status_code == 200
        message += (" Townlight also told Google to end the permission." if told else
                    " But Townlight could not tell Google to end the permission. You can end it in "
                    "the Google Account of this mailbox.")
    return {**new, "message": message}


desk = SignInDesk()


async def stop_mail_sign_in() -> None:
    """The program that runs the server calls this at its end, as it does for the local AI."""
    await desk.stop()
