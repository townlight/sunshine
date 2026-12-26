"""Sign-in with Microsoft and Google for the request mailbox, against a stand-in on this computer.

After every test the `town` fixture looks for three things: a call that the program may not make, a try
to leave this computer, and any secret in the log, the output, a route answer or the database.
"""

import asyncio
import base64
import contextlib
import http.client
import json
import logging
import random
import re
import socket
import subprocess
import threading
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import sqlalchemy as sa
from sqlalchemy import func, select, text

import townlight_records.database
from tests import mail_stand_in
from tests.conftest import test_session_maker as session_factory
from tests.mail_stand_in import BOX, GMAIL, GOOGLE, GRAPH, LOGIN, MS_CLIENT, TENANT, Reply
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_answers import _alembic
from tests.test_request_pile_mailbox import FakeIMAPServer, _patch_ssl
from tests.test_townlight_core_migration_gates import _ephemeral_db_sync_url
from tests.test_townlight_core_migration_gates import fresh_db as fresh_db  # noqa: PLC0414
from townlight_records.models.audit import AuditLog
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestImport, RequestMailSeen
from townlight_records.request_pile import mail_read, mail_sign_in, mail_web, mailbox, service
from townlight_records.request_pile.mail_web import MailCallError
from townlight_records.request_pile.queries import get_settings_row
from townlight_records.security.at_rest import decrypt_json, is_encrypted

PREFIX = "/desktop/v1/request-pile"
KINDS = ("microsoft", "google")
MAIL_HOST = {"microsoft": GRAPH, "google": GMAIL}
TOKEN_HOST = {"microsoft": LOGIN, "google": GOOGLE}
READ = {"microsoft": "https://graph.microsoft.com/Mail.Read",
        "google": "https://www.googleapis.com/auth/gmail.readonly"}
both = pytest.mark.parametrize("kind", KINDS)


def eml(number, *, message_id=True, words="", when=None, extra=b""):
    head = [f"From: Ada Quill <ada{number}@example.org>",
            f"Date: {(when or ago(1)).strftime('%a, %d %b %Y %H:%M:%S +0000')}",
            *([f"Message-ID: <m{number}@example.org>"] if message_id else []),
            f"Subject: Road plan {number}", "MIME-Version: 1.0",
            'Content-Type: text/plain; charset="utf-8"']
    body = words or f"Please send the road plan number {number} for Alder Street."
    return ("\r\n".join(head) + "\r\n\r\n" + body + "\r\n").encode() + extra


def ago(days, **more):
    return datetime.now(UTC).replace(microsecond=0) - timedelta(days=days, **more)


class Clock:
    """Time for the mail calls. Waiting takes no time in a test."""

    def __init__(self):
        self.now, self.waits = 1000.0, []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)


class Town:
    def __init__(self, api, proof, actor_id, stand_in, outside):
        self.api, self.actor_id = api, actor_id
        self.headers = {"X-Townlight-Session": proof}
        self.at, self.outside = stand_in, outside
        self.clock = Clock()
        self.web = mail_web.MailWeb(
            transport=stand_in.transport, sleep=self.clock.sleep, clock=self.clock)
        self.desk = mail_sign_in.SignInDesk(self.web)
        self.answers = []

    async def call(self, method, path, status=200, **data):
        response = await self.api.request(
            method, f"{PREFIX}{path}", headers=self.headers, **data)
        assert response.status_code == status, response.text
        body = response.json()
        self.answers.append({k: v for k, v in body.items() if k != "open_url"})
        return body

    async def start(self, kind="microsoft", status=200, **change):
        data = {"kind": kind, "client_id": MS_CLIENT, "tenant_id": TENANT, "address": BOX}
        if kind == "google":
            data |= {"client_id": mail_stand_in.GOOGLE_CLIENT, "tenant_id": None}
            if self.at.client_secret:
                data["client_secret"] = self.at.client_secret
        return await self.call("POST", "/mailbox/sign-in", status, json={**data, **change})

    async def browser(self, address, method="GET", headers=None):
        """The browser opens the address on this computer. Not with httpx, because its log would hold
        the address, and the log must show only what the program itself writes."""
        url = urlsplit(address)

        def visit():
            line = http.client.HTTPConnection("127.0.0.1", url.port, timeout=10)
            try:
                line.request(method, f"{url.path}?{url.query}",
                             headers={"Host": url.netloc, **(headers or {})})
                answer = line.getresponse()
                return httpx.Response(answer.status, headers=answer.getheaders(),
                                      content=answer.read())
            finally:
                line.close()

        return await asyncio.to_thread(visit)

    async def until(self, sign_in, *states):
        for _ in range(500):
            view = await self.call("GET", f"/mailbox/sign-in/{sign_in['id']}")
            if view["state"] in states:
                return view
            await asyncio.sleep(0.01)
        raise AssertionError(view)

    async def finish(self, sign_in, **change):
        page = await self.browser(self.at.authorize(sign_in["open_url"], **change))
        assert page.status_code == 200
        return await self.until(sign_in, "ready", "failed")

    async def version(self):
        return (await self.call("GET", "/settings"))["version"]

    async def use(self, sign_in, status=200):
        return await self.call("POST", f"/mailbox/sign-in/{sign_in['id']}/use", status,
                               json={"version": await self.version()})

    async def signed_in(self, kind="microsoft", **change):
        sign_in = await self.start(kind, **change)
        view = await self.finish(sign_in)
        assert view["state"] == "ready", view
        return await self.use(sign_in)

    async def read(self, status=200):
        return await self.call("POST", "/imports/mailbox", status, json={})

    async def add(self, preview, status=200):
        return await self.call("POST", f"/imports/{preview['id']}/add", status,
                               json={"leave_out": []})

    async def settings(self):
        async with session_factory() as session:
            return await get_settings_row(session)

    async def token(self):
        saved = (await self.settings()).mailbox_token
        return decrypt_json(saved) if saved else None

    async def count(self, model):
        async with session_factory() as session:
            return await session.scalar(select(func.count()).select_from(model))

    async def audit(self, action):
        async with session_factory() as session:
            return [row.details for row in (await session.execute(
                select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
            )).scalars()]

    async def database(self):
        async with session_factory() as session:
            tables = (await session.execute(text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))).scalars().all()
            return "\n".join([str(row) for table in tables for row in (await session.execute(
                text(f'SELECT t::text FROM "{table}" t'))).scalars()])


@pytest.fixture
def outside(monkeypatch):
    guard = mail_stand_in.Outside(monkeypatch)
    yield guard
    assert guard.tried == [], "something tried to leave this computer"


@pytest.fixture
async def town(native_api, outside, monkeypatch, tmp_path, caplog, capfd):
    api, proof, actor_id, _app = native_api
    # `set_level` also sets the level of the one handler, so the lowest level comes last.
    caplog.set_level(logging.INFO, logger="sqlalchemy")
    for name in ("httpx", "httpcore", "townlight_records", "townlight_core", None):
        caplog.set_level(logging.DEBUG, logger=name)
    stand_in = mail_stand_in.StandIn(tmp_path)
    here = Town(api, proof, actor_id, stand_in, outside)
    monkeypatch.setattr(mail_sign_in, "desk", here.desk)
    try:
        yield here
        await here.desk.stop()
        assert stand_in.faults() == []
        # `caplog.records` is empty again here. The log of the test itself is in its own phase.
        records = [*caplog.get_records("setup"), *caplog.get_records("call")]
        assert records
        places = {
            "log": "\n".join(f"{record.getMessage()} {record.args} {record.exc_info} "
                             f"{record.exc_text}" for record in records),
            "output": "".join(capfd.readouterr()),
            "answers": json.dumps(here.answers), "database": await here.database()}
        for place, words in places.items():
            found = [secret[:12] for secret in stand_in.secrets if secret in words]
            assert found == [], f"a secret is in the {place}"
    finally:
        await here.desk.stop()
        stand_in.stop()


# --- Sign in ------------------------------------------------------------------------------------


@both
async def test_from_the_sign_in_to_the_pile(town, kind):  # Marks 1, 2, 9, 10.
    town.at.client_secret = town.at.secret("client") if kind == "google" else ""
    for number in range(3):
        town.at.add(f"id-{number}", eml(number), ago(number + 1))
    before = town.at.picture()
    sign_in = await town.start(kind)
    url = urlsplit(sign_in["open_url"])
    query = {name: values[0] for name, values in parse_qs(url.query).items()}
    if kind == "microsoft":
        assert f"{url.scheme}://{url.netloc}{url.path}" == (
            f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize")
        assert query["scope"] == (
            "openid profile offline_access https://graph.microsoft.com/Mail.Read")
        assert re.fullmatch(r"http://localhost:\d+/townlight-mail", query["redirect_uri"])
    else:
        assert f"{url.scheme}://{url.netloc}{url.path}" == (
            "https://accounts.google.com/o/oauth2/v2/auth")
        assert query["scope"] == (
            "openid email https://www.googleapis.com/auth/gmail.readonly")
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+/townlight-mail", query["redirect_uri"])
    assert query["login_hint"] == BOX and query["prompt"] == "select_account"
    assert town.at.client_secret not in sign_in["open_url"] or not town.at.client_secret
    assert len({query["state"], query["nonce"], query["code_challenge"], sign_in["id"]}) == 4
    assert all(len(query[name]) >= 43 for name in ("state", "nonce", "code_challenge"))

    assert (await town.until(sign_in, "waiting"))["message"] == ""
    page = await town.browser(town.at.authorize(sign_in["open_url"]))
    assert "You can close this page and go back to Townlight." in page.text
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["referrer-policy"] == "no-referrer"
    view = await town.until(sign_in, "ready", "failed")
    assert view["state"] == "ready" and view["signed_in_as"] == BOX
    assert view["message"] == f"You signed in as {BOX}. Townlight will read the folder Inbox."
    settings = await town.settings()
    assert (settings.mailbox_kind, settings.mailbox_token) == ("imap", None)
    assert town.at.mail_calls() == []

    saved = await town.use(sign_in)
    assert saved["configured"] is True and saved["kind"] == kind
    assert (saved["signed_in_as"], saved["address"], saved["folder"]) == (BOX, BOX, "Inbox")
    assert saved["signed_in_at"] and saved["last_read_at"] is None
    assert not {"token", "client_secret", "refresh_token"} & set(saved)
    settings = await town.settings()
    assert is_encrypted(settings.mailbox_token)
    assert (await town.token())["refresh_token"] in town.at.refresh
    assert (await town.token())["client_secret"] == town.at.client_secret
    # The sign-in is used up.
    await town.call("GET", f"/mailbox/sign-in/{sign_in['id']}", 404)

    preview = await town.read()
    assert preview["counts"]["rows"] == preview["counts"]["ready"] == 3
    assert preview["message"] == "3 messages were read into the preview."
    assert (await town.add(preview))["added"] == 3
    assert await town.count(RecordsRequest) == 3
    assert town.at.picture() == before
    assert (await town.call("GET", "/settings"))["mailbox"]["last_problem"] is None
    done = (await town.audit("request-pile-mailbox-sign-in"))[0]
    assert done["kind"] == kind and done["account"] == BOX and done["address"] == BOX
    assert done["shared"] is False and done["folder"] == "Inbox"
    assert (await town.audit("request-pile-read-mailbox"))[0]["kind"] == kind


@both
async def test_only_the_one_right_call_of_the_browser_counts(town, kind):  # Mark 3.
    sign_in = await town.start(kind)
    good = town.at.authorize(sign_in["open_url"])
    base, port = good.split("?")[0], urlsplit(good).port
    for wrong in (
            re.sub(r"state=[^&]+", "state=wrong", good), re.sub(r"&state=[^&]+", "", good),
            good + "&state=second", re.sub(r"code=[^&]+&", "", good), good + "&error=x",
            good.replace("/townlight-mail", "/other"), base):
        page = await town.browser(wrong)
        assert page.status_code == 400 and "not for an open sign-in" in page.text
    assert (await town.browser(good, headers={"Host": f"evil.example:{port}"})).status_code == 400
    assert (await town.browser(good, "POST")).status_code == 400
    assert town.at.calls == []
    assert (await town.until(sign_in, "waiting"))["signed_in_as"] == ""

    assert (await town.browser(good)).status_code == 200
    view = await town.until(sign_in, "ready", "failed")
    assert view["state"] == "ready"
    # A second answer finds nobody.
    with pytest.raises(ConnectionError):
        await town.browser(good)
    assert len(town.at.calls) == 1
    assert await town.token() is None


async def test_two_answers_at_once_make_one_token_call(town):  # Mark 3.
    sign_in = await town.start()
    good = town.at.authorize(sign_in["open_url"])
    pages = await asyncio.gather(*(town.browser(good) for _ in range(5)), return_exceptions=True)
    assert [getattr(page, "status_code", 0) for page in pages].count(200) == 1
    await town.until(sign_in, "ready")
    assert len(town.at.calls) == 1


async def test_the_listener_is_only_on_this_computer(town):
    sign_in = await town.start()
    port = urlsplit(parse_qs(urlsplit(sign_in["open_url"]).query)["redirect_uri"][0]).port
    # Another address of the same computer does not answer.
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.2", port), 1)
    socket.create_connection(("127.0.0.1", port), 1).close()


async def test_after_ten_minutes_nothing_counts(town, monkeypatch):  # Mark 3.
    assert mail_sign_in.BROWSER_SECONDS == mail_sign_in.READY_SECONDS == 600
    monkeypatch.setattr(mail_sign_in, "BROWSER_SECONDS", 0.2)
    sign_in = await town.start()
    good = town.at.authorize(sign_in["open_url"])
    view = await town.until(sign_in, "failed")
    assert view["message"] == "The sign-in was not finished. Nothing was changed."
    with pytest.raises(ConnectionError):
        await town.browser(good)
    assert town.at.calls == []
    # Also when the person signed in but did not press the button.
    monkeypatch.setattr(mail_sign_in, "BROWSER_SECONDS", 600)
    monkeypatch.setattr(mail_sign_in, "READY_SECONDS", 0.2)
    second = await town.start()
    await town.finish(second)
    found = town.desk.find(uuid.UUID(second["id"]), SimpleNamespace(id=town.actor_id))
    await town.until(second, "failed")
    assert found.grant is None
    await town.use(second, 422)
    assert await town.token() is None
    assert [entry["reason"] for entry in await town.audit("request-pile-mailbox-sign-in-failed")
            ] == ["timed-out", "timed-out"]


MS_WIDE = "This app can do more than read mail, so Townlight did not use it. Ask your administrator "


@pytest.mark.parametrize(("kind", "shared", "scope", "words"), [
    ("microsoft", False, "https://graph.microsoft.com/Mail.Read Mail.Send", "only Mail.Read."),
    ("microsoft", False, "Mail.Read Mail.ReadWrite", "only Mail.Read."),
    ("microsoft", False, "Mail.Read Mail.Read.Shared", "only Mail.Read."),
    ("microsoft", True, "Mail.Read Mail.Read.Shared", "only Mail.Read.Shared."),
    ("google", False, f"{READ['google']} https://mail.google.com/", "permission to read mail."),
    ("google", False, f"{READ['google']} https://www.googleapis.com/auth/gmail.modify",
     "permission to read mail."),
    ("google", False, "openid email", "Google did not give Townlight the permission to read mail."),
    ("microsoft", False, "openid profile User.Read",
     "Microsoft did not give Townlight the permission to read mail."),
    ("microsoft", False, "", "Microsoft did not give Townlight the permission to read mail."),
])
async def test_a_wrong_permission_is_thrown_away(town, kind, shared, scope, words):  # Mark 4.
    town.at.scope = scope
    sign_in = await town.start(kind, shared=shared)
    view = await town.finish(sign_in)
    assert view["state"] == "failed" and words in view["message"]
    assert view["message"].startswith(MS_WIDE) == ("did not give" not in words)
    await town.use(sign_in, 422)
    assert await town.token() is None and town.at.mail_calls() == []


@pytest.mark.parametrize(("kind", "shared", "scope"), [
    ("microsoft", False, "openid profile email offline_access User.Read mail.read"),
    ("microsoft", True, "https://graph.microsoft.com/Mail.Read.Shared"),
    ("google", False, f"openid https://www.googleapis.com/auth/userinfo.email {READ['google']}"),
])
async def test_the_allowed_permissions_in_each_form(town, kind, shared, scope):  # Mark 4.
    town.at.scope = scope
    assert (await town.finish(await town.start(kind, shared=shared)))["state"] == "ready"


@both
async def test_the_wrong_account_is_refused_with_both_addresses(town, kind):  # Mark 5.
    town.at.user = "pat@town.example"
    sign_in = await town.start(kind)
    view = await town.finish(sign_in)
    words = ("You signed in as pat@town.example, but the mailbox is records@town.example. "
             "Sign in with that account")
    assert view["message"] == words + (
        "." if kind == "google" else ", or tick the shared mailbox box.")
    assert view["state"] == "failed"
    await town.use(sign_in, 422)
    assert await town.token() is None


async def test_a_shared_mailbox_is_read_with_the_clerks_account(town):
    town.at.user = "pat@town.example"
    town.at.add("id-1", eml(1), ago(1))
    sign_in = await town.start(shared=True)
    query = parse_qs(urlsplit(sign_in["open_url"]).query)
    assert "Mail.Read.Shared" in query["scope"][0] and "login_hint" not in query
    view = await town.finish(sign_in)
    assert view["message"] == ("You signed in as pat@town.example. Townlight will read the folder "
                               "Inbox of records@town.example.")
    saved = await town.use(sign_in)
    assert saved["shared"] is True and saved["signed_in_as"] == "pat@town.example"
    assert (await town.read())["counts"]["ready"] == 1


APPROVAL = ("Microsoft needs your administrator's approval. Ask them to do step 6, then sign in "
            "again.")
BLOCKED = ("Your Google administrator does not allow this app yet. Give them the step 'Trust "
           "internal apps'.")
REGISTRATION = ("{} did not accept the app registration. Ask your administrator to check it, then "
                "sign in again.")
NOTHING = "The sign-in was not finished. Nothing was changed."


@pytest.mark.parametrize(("kind", "error", "text_from_there", "words"), [
    ("microsoft", "consent_required", "", APPROVAL),
    ("microsoft", "access_denied", "AADSTS65004: the person declined", APPROVAL),
    ("microsoft", "access_denied", "AADSTS90094: needs an administrator", APPROVAL),
    ("microsoft", "access_denied", "the user cancelled", NOTHING),
    ("microsoft", "temporarily_unavailable", "",
     "Townlight could not reach Microsoft. Try again later."),
    ("microsoft", "<b>strange</b>", "",
     "Townlight did not understand the answer from Microsoft. Try again later."),
    ("google", "admin_policy_enforced", "", BLOCKED),
    ("google", "access_denied", "", NOTHING),
    ("google", "org_internal", "", REGISTRATION.format("Google")),
])
async def test_a_refusal_in_the_browser_has_its_own_text(  # Mark 6.
        town, kind, error, text_from_there, words):
    marker = town.at.secret("description")
    sign_in = await town.start(kind)
    view = await town.finish(
        sign_in, code="", error=error, error_description=f"{text_from_there} {marker}")
    assert (view["state"], view["message"]) == ("failed", words)
    assert town.at.calls == []
    failed = await town.audit("request-pile-mailbox-sign-in-failed")
    assert len(failed) == 1 and failed[0]["kind"] == kind and error not in str(failed) + "x" * (
        error == "access_denied")


@pytest.mark.parametrize(("kind", "error", "more", "words"), [
    ("microsoft", "invalid_grant", {"error_codes": [65001]}, APPROVAL),
    ("microsoft", "consent_required", {}, APPROVAL),
    ("microsoft", "invalid_grant", {"error_codes": [70008]}, NOTHING),
    ("microsoft", "invalid_client", {}, REGISTRATION.format("Microsoft")),
    ("google", "admin_policy_enforced", {}, BLOCKED),
])
async def test_a_refusal_at_the_token_address(town, kind, error, more, words):  # Mark 6.
    town.at.answers.append(lambda call: town.at.refuse(error, **more))
    view = await town.finish(await town.start(kind))
    assert (view["state"], view["message"]) == ("failed", words)
    assert len(town.at.calls) == 1


@pytest.mark.parametrize(("kind", "claims"), [
    ("microsoft", {"nonce": "another"}), ("microsoft", {"nonce": None}),
    ("microsoft", {"aud": "another"}), ("microsoft", {"exp": 1000}), ("microsoft", {"exp": None}),
    ("microsoft", {"iss": "https://login.microsoftonline.com/other/v2.0"}),
    ("microsoft", {"iss": "https://evil.example/", "tid": TENANT}),
    ("microsoft", {"tid": MS_CLIENT,
                   "iss": f"https://login.microsoftonline.com/{MS_CLIENT}/v2.0"}),
    ("microsoft", {"preferred_username": None}),
    ("microsoft", {"preferred_username": "<b>records@town.example"}),
    ("google", {"iss": "https://evil.example"}), ("google", {"nonce": "another"}),
    ("google", {"email_verified": False}), ("google", {"aud": "another"}),
    ("google", {"exp": 1000}),
])
async def test_an_id_token_that_does_not_fit_is_refused(town, kind, claims):
    town.at.claims = claims
    view = await town.finish(await town.start(kind))
    assert view["state"] == "failed" and view["signed_in_as"] == ""
    assert "did not understand the answer" in view["message"]


def test_the_id_token_of_a_town_that_typed_its_domain():
    box = SimpleNamespace(kind="microsoft", client_id=MS_CLIENT, tenant_id="town.example")
    claims = {"aud": MS_CLIENT, "nonce": "n", "tid": TENANT, "preferred_username": BOX,
              "exp": datetime.now(UTC) + timedelta(hours=1)}

    def name(issuer):
        return mail_sign_in.account_name(
            jwt.encode({**claims, "iss": issuer}, "x" * 32), box, "n")

    assert name(f"https://login.microsoftonline.com/{TENANT}/v2.0") == BOX
    for issuer in ("https://login.microsoftonline.com/town.example/v2.0",
                   f"https://sts.example/{TENANT}/v2.0"):
        with pytest.raises(MailCallError):
            name(issuer)
    for junk in (None, "", "a.b.c", 7, "é"):
        with pytest.raises(MailCallError):
            mail_sign_in.account_name(junk, box, "n")


@pytest.mark.parametrize(("change", "words"), [
    ({"client_id": "abc"}, "application (client) ID"), ({"tenant_id": None}, "directory (tenant)"),
    ({"tenant_id": "common"}, "directory (tenant)"), ({"tenant_id": "organizations"}, "directory"),
    ({"tenant_id": "a.example/../x"}, "directory"), ({"tenant_id": "a.example?x=1"}, "directory"),
    ({"client_secret": "hush"}, "no client secret"), ({"address": "records"}, "email address"),
    ({"address": "a/b@town.example"}, "email address"), ({"folder": "  "}, "Enter the folder"),
    ({"read_from": "1999-12-31"}, "from the year 2000"), ({"read_from": "2999-01-01"}, "2000"),
    ({"kind": "google", "client_id": "abc", "tenant_id": None}, "client ID"),
    ({"kind": "google", "client_id": mail_stand_in.GOOGLE_CLIENT, "tenant_id": None,
      "shared": True}, "only for Microsoft"),
])
async def test_what_a_person_typed_is_checked(town, change, words):
    answer = await town.start(status=422, **change)
    assert words in answer["detail"]
    assert town.desk._now is None


async def test_one_sign_in_at_a_time(town):
    first = await town.start()
    other = SimpleNamespace(id=uuid.uuid4(), full_name="Dana Example")
    data = SimpleNamespace(kind="microsoft", client_id=MS_CLIENT, tenant_id=TENANT, folder="Inbox",
                           client_secret=None, address=BOX, shared=False, read_from=None)
    async with session_factory() as session:
        with pytest.raises(service.ConflictError) as busy:
            await town.desk.start(session, data, actor=other, native_role="records-staff")
        assert str(busy.value) == (
            "Synthetic Records Officer is signing in now. Try again in a few minutes.")
        # Nobody else can look at it, use it or stop it.
        key = uuid.UUID(first["id"])
        for tried in (town.desk.use(session, key, 1, actor=other, native_role=""),
                      town.desk.cancel(session, key, actor=other)):
            with pytest.raises(service.NotFoundError):
                await tried
    # The same person can start again. The first one is over.
    good = town.at.authorize(first["open_url"])
    second = await town.start()
    await town.call("GET", f"/mailbox/sign-in/{first['id']}", 404)
    with pytest.raises(ConnectionError):
        await town.browser(good)
    await town.call("DELETE", f"/mailbox/sign-in/{second['id']}")
    assert town.desk._now is None
    await town.call("DELETE", f"/mailbox/sign-in/{second['id']}", 404)
    # A failed one does not block the next person.
    third = await town.start()
    await town.finish(third, code="", error="access_denied")
    async with session_factory() as session:
        await town.desk.start(session, data, actor=other, native_role="records-staff")
    assert town.desk._now.actor_name == "Dana Example"
    assert town.at.calls == []


async def test_the_end_of_the_program_closes_the_sign_in(town):
    sign_in = await town.start()
    good, task = town.at.authorize(sign_in["open_url"]), town.desk._now.task
    await mail_sign_in.stop_mail_sign_in()
    assert task.done()
    with pytest.raises(ConnectionError):
        await town.browser(good)
    await mail_sign_in.stop_mail_sign_in()


async def test_the_records_server_stops_the_sign_in_at_its_end(town, monkeypatch):
    stopped = []

    async def stop():
        stopped.append(True)

    monkeypatch.setattr(mail_sign_in, "stop_mail_sign_in", stop)
    # The migrations at the start are not a part of this test.
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0))
    app = town.api._transport.app
    async with app.router.lifespan_context(app):
        assert stopped == []
    assert stopped == [True]


async def test_settings_that_changed_during_the_sign_in(town):
    sign_in = await town.start()
    await town.finish(sign_in)
    await town.call("POST", f"/mailbox/sign-in/{sign_in['id']}/use", 409,
                    json={"version": await town.version() + 1})
    await town.call("PUT", "/mailbox", json={
        "host": "mail.example.invalid", "port": 993, "username": "clerk", "folder": "INBOX",
        "password": "made-up"})
    answer = await town.use(sign_in, 409)
    assert "changed by someone else" in answer["detail"]
    settings = await town.settings()
    assert (settings.mailbox_kind, settings.mailbox_token) == ("imap", None)


async def test_a_change_to_a_mail_server_removes_the_token_and_back(town):
    await town.signed_in()
    login = {"host": "mail.example.invalid", "port": 993, "username": "clerk", "folder": "INBOX"}
    await town.call("PUT", "/mailbox", 422, json=login)  # No old password to keep.
    assert await town.token() is not None
    view = await town.call("PUT", "/mailbox", json={**login, "password": "made-up"})
    assert view["kind"] == "imap" and view["address"] == view["client_id"] == ""
    assert await town.token() is None
    view = await town.signed_in()
    settings = await town.settings()
    assert settings.mailbox_password is None and settings.mailbox_host is None
    assert view["kind"] == "microsoft"


async def test_the_saved_google_secret_is_used_again(town):
    town.at.client_secret = town.at.secret("client")
    await town.signed_in("google")
    await town.signed_in("google", client_secret=None)
    assert (await town.token())["client_secret"] == town.at.client_secret


# --- Read ---------------------------------------------------------------------------------------


@both
async def test_1200_messages_in_mixed_order_each_once(town, kind):  # Marks 11, 9, 18.
    town.at.page = 400
    numbers = list(range(1200))
    random.Random(4).shuffle(numbers)
    for number in numbers:
        town.at.add(f"id-{number}", eml(number), ago(1 + number % 20, seconds=number % 7))
    await town.signed_in(kind)
    town.clock.waits.clear()
    start = town.clock.now
    left = []
    for _ in range(3):
        preview = await town.read()
        left.append(preview["mailbox_left"])
        assert preview["counts"]["already_here"] == 0
        await town.add(preview)
    assert left == [700, 200, 0]
    async with session_factory() as session:
        texts = (await session.execute(select(RecordsRequest.description))).scalars().all()
    assert len(texts) == 1200
    assert {int(re.search(r"number (\d+)", words)[1]) for words in texts} == set(numbers)
    assert await town.count(RequestMailSeen) == 1200
    if kind == "google":
        # 1,200 messages of 60 units, at 90 units a second.
        assert town.clock.now - start > 1200 * 60 / 90 - 2


async def test_500_google_messages_stay_under_the_limit_of_google(town):  # Mark 18.
    spent = []
    units = {"labels": 1, "messages": 5}

    def write_down(call):
        if call.host == GMAIL:
            spent.append((town.clock.now, units.get(call.path.split("/")[-1], 60)))

    town.at.answers.append(write_down)
    for number in range(500):
        town.at.add(f"id-{number}", eml(number), ago(2))
    await town.signed_in("google")
    begin = town.clock.now
    assert (await town.read())["mailbox_left"] == 0
    assert sum(cost for _, cost in spent) >= 500 * 60
    for moment, _ in spent:
        assert sum(cost for at, cost in spent if moment <= at < moment + 60) < 6000
    # And inside the time that the app waits.
    assert town.clock.now - begin < mail_read.READ_SECONDS


@both
async def test_only_an_added_message_is_not_offered_again(town, kind):  # Mark 12.
    town.at.add("id-1", eml(1), ago(2))
    town.at.add("id-2", eml(2), ago(1))
    await town.signed_in(kind)
    first = await town.read()
    await town.call("POST", f"/imports/{first['id']}/discard")
    again = await town.read()
    assert again["counts"]["ready"] == 2 and await town.count(RequestMailSeen) == 0
    await town.add(again)
    town.at.add("id-3", eml(3), ago(0))
    third = await town.read()
    assert third["counts"]["rows"] == 1 and third["counts"]["ready"] == 1
    await town.add(third)
    empty = await town.read()
    assert empty["counts"]["rows"] == 0
    assert empty["message"] == "0 messages were read into the preview."


@both
async def test_a_read_that_stops_gives_the_same_mail_next_time(town, kind):  # Mark 13.
    for number in range(4):
        town.at.add(f"id-{number}", eml(number), ago(2))
    await town.signed_in(kind)
    reached, go_on = threading.Event(), threading.Event()
    loads = []

    def hold(call):
        if call.host == MAIL_HOST[kind] and re.search(r"/messages/", call.path):
            loads.append(call)
            if len(loads) == 3:
                reached.set()
                go_on.wait(10)

    town.at.answers.append(hold)
    before = await town.settings()
    reading = asyncio.create_task(town.read())
    await asyncio.to_thread(reached.wait, 10)
    reading.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await reading
    go_on.set()
    town.at.answers.clear()
    assert await town.count(RequestImport) == await town.count(RequestMailSeen) == 0
    after = await town.settings()
    assert after.mailbox_read_from == before.mailbox_read_from
    assert after.mailbox_last_read_at is None
    assert (await town.read())["counts"]["ready"] == 4


ENDED = ("The sign-in has ended. This happens after a password change or a long break. Choose Sign "
         "in again. No request was lost.")


@both
async def test_mail_that_came_while_the_sign_in_was_ended(town, kind):  # Mark 14.
    town.at.add("id-1", eml(1), ago(3))
    await town.signed_in(kind)
    await town.add(await town.read())
    town.at.refresh.clear()
    town.at.access.clear()
    town.at.add("id-2", eml(2), ago(1))
    day = (await town.settings()).mailbox_read_from
    assert (await town.read(422))["detail"] == ENDED
    assert (await town.call("GET", "/settings"))["mailbox"]["last_problem"] == ENDED
    assert (await town.settings()).mailbox_read_from == day
    failed = (await town.audit("request-pile-read-mailbox"))[-1]
    assert (failed["ok"], failed["reason"], failed["kind"]) == (False, "sign-in-ended", kind)
    town.at.add("id-3", eml(3), ago(0))
    view = await town.signed_in(kind)
    assert view["last_problem"] is None and view["read_from"] == day.isoformat()
    assert (await town.read())["counts"]["ready"] == 2


async def test_from_a_mail_server_to_google_without_doubles(town, monkeypatch):  # Mark 15.
    # A message without a Message-ID can only be told by its bytes.
    raws = [eml(1), eml(2, message_id=False)]
    server = FakeIMAPServer(list(enumerate(raws, start=1)))
    _patch_ssl(monkeypatch, server)
    try:
        await town.call("PUT", "/mailbox", json={
            "host": "mail.example.invalid", "port": 993, "username": BOX, "folder": "INBOX",
            "password": "made-up"})
        assert (await town.add(await town.read()))["added"] == 2
    finally:
        server.stop()
    for number, raw in enumerate(raws):
        town.at.add(f"id-{number}", raw, ago(1))
    town.at.add("id-9", eml(9), ago(0))
    await town.signed_in("google")
    preview = await town.read()
    assert (preview["counts"]["already_here"], preview["counts"]["ready"]) == (2, 1)
    await town.add(preview)
    assert await town.count(RecordsRequest) == 3


@both
async def test_a_message_of_30_mib_is_a_problem_row(town, kind):  # Mark 16.
    for number in (1, 3):
        town.at.add(f"id-{number}", eml(number), ago(3 - number / 2))
    town.at.add("id-2", eml(2, extra=b"x" * (30 * 1024 * 1024)), ago(2))
    await town.signed_in(kind)
    rows, reads = [], 0
    while True:
        preview = await town.read()
        reads += 1
        rows += (await town.call("GET", f"/imports/{preview['id']}"))["rows"]
        await town.add(preview)
        if not preview["mailbox_left"]:
            break
    assert reads <= 3
    problems = [row for row in rows if row["problem"]]
    assert len(rows) == 3 and len(problems) == 1
    assert problems[0]["problem"].startswith(mailbox._TOO_LARGE_TEXT)
    assert problems[0]["contact"] == "ada2@example.org"
    assert await town.count(RecordsRequest) == 2


async def test_a_next_page_on_another_host_gets_no_token(town):  # Mark 17.
    await town.signed_in()
    for link in (
            "https://evil.example/v1.0/users/x/messages", "http://graph.microsoft.com/v1.0/users/x",
            "https://graph.microsoft.com.evil.example/v1.0/users/x/messages",
            "https://graph.microsoft.com@evil.example/v1.0/users/x/messages",
            "https://graph.microsoft.com:8443/v1.0/users/x/messages", "//evil.example/", 7):
        def page(call, link=link):
            if call.host == GRAPH and call.path.endswith("/messages"):
                return Reply.of({"value": [], "@odata.nextLink": link})
            return None

        town.at.answers[:] = [page]
        seen = len(town.at.calls)
        answer = await town.read(422)
        assert "did not understand the answer" in answer["detail"]
        assert len(town.at.calls) == seen + 2  # The token and the first page.


@both
async def test_a_redirect_is_not_followed(town, kind):  # Mark 17.
    await town.signed_in(kind)
    # To the right host too: only an address that the program made itself is used.
    for host in ("evil.example", MAIL_HOST[kind]):
        town.at.answers[:] = [
            lambda call, host=host: Reply(302, b"", {"Location": f"https://{host}/x"})
            if call.host == MAIL_HOST[kind] else None]
        seen = len(town.at.calls)
        await town.read(422)
        assert len(town.at.calls) == seen + 2
    town.at.answers[:] = [lambda call: Reply(307, b"", {"Location": "https://evil.example/x"})]
    seen = len(town.at.calls)
    await town.read(422)
    assert len(town.at.calls) == seen + 1


@pytest.mark.parametrize(("method", "address"), [
    ("POST", "https://graph.microsoft.com/v1.0/me/sendMail"),
    ("DELETE", "https://gmail.googleapis.com/gmail/v1/users/me/messages/1"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/drafts"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/../drafts"),
    ("GET", "https://graph.microsoft.com/beta/users/x/messages"),
    ("GET", "https://graph.microsoft.com/v1.0/users/../../beta/x"),
    ("GET", "https://GRAPH.microsoft.com.evil.example/v1.0/users/x"),
    ("GET", "https://graph.microsoft.com/v1.0/users/%2e%2e/%2e%2e/beta/x"),
    ("GET", "https://graph.microsoft.com/v1.0/users/..%2F..%2Fbeta/x"),
    ("GET", "https://a:b@graph.microsoft.com/v1.0/users/x"),
    ("GET", "http://graph.microsoft.com/v1.0/users/x"),
    ("POST", "https://login.microsoftonline.com/x/oauth2/v2.0/devicecode"),
    ("POST", "https://login.microsoftonline.com/x/y/oauth2/v2.0/token"),
    ("GET", "https://oauth2.googleapis.com/token"), ("POST", "https://accounts.google.com/token"),
    ("POST", "https://oauth2.googleapis.com/tokeninfo"), ("GET", "nonsense"), ("GET", None),
])
def test_the_fixed_list_of_calls(method, address):
    with pytest.raises(MailCallError) as refused:
        mail_web.checked(method, address)
    assert refused.value.reason == "refused"


async def test_a_proxy_in_the_environment_is_not_used(outside, monkeypatch, tmp_path):
    called = []

    async def proxy(_reader, writer):
        called.append(True)
        writer.close()

    server = await asyncio.start_server(proxy, "127.0.0.1", 0)
    here = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, here)
    keys = tmp_path / "keys"
    monkeypatch.setenv("SSLKEYLOGFILE", str(keys))
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing"))
    waited = Clock()
    # The real one, not the stand-in.
    async with mail_web.MailWeb(sleep=waited.sleep).line(30) as line:
        with pytest.raises(MailCallError) as failed:
            await line.get("https://graph.microsoft.com/v1.0/users/x/messages", token="t")
    server.close()
    assert failed.value.reason == "no-connection" and called == []
    assert outside.tried == [GRAPH] * 3
    outside.tried.clear()
    context = mail_web.tls_context()
    assert context.keylog_filename is None and not keys.exists()
    assert context.check_hostname and context.get_ca_certs()


async def test_a_server_with_a_strange_certificate_gets_nothing(town, monkeypatch):
    # Nobody can add a root through the environment.
    monkeypatch.setenv("SSL_CERT_FILE", str(town.at.cert))
    monkeypatch.setenv("SSL_CERT_DIR", str(town.at.cert.parent))
    await town.signed_in()
    transport = town.at.transport()
    transport._pool._ssl_context = mail_web.tls_context()  # Does not know the root of the test.
    town.web._transport = lambda: transport
    seen = len(town.at.calls)
    answer = await town.read(422)
    assert answer["detail"] == "Townlight could not reach Microsoft. Try again later."
    assert len(town.at.calls) == seen


@both
async def test_no_lock_and_no_open_transaction_during_the_network(town, kind):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in(kind)
    engine = sa.create_engine(
        str(townlight_records.database.async_session_maker.kw["bind"].url.render_as_string(
            hide_password=False)).replace("+asyncpg", "+psycopg2"), poolclass=sa.pool.NullPool)
    looks = []

    def look(call):
        with engine.connect() as connection:
            looks.append((call.host, connection.scalar(sa.text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND state LIKE 'idle in transaction%'")), connection.scalar(sa.text(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'"
                    " AND database = (SELECT oid FROM pg_database"
                    " WHERE datname = current_database())"))))

    town.at.answers.append(look)
    await town.read()
    sign_in = await town.start(kind)
    await town.browser(town.at.authorize(sign_in["open_url"]))
    while town.desk._now.step == "waiting":  # Asking by the route would open a session of its own.
        await asyncio.sleep(0.01)
    await town.use(sign_in)
    await town.call("DELETE", "/mailbox")
    engine.dispose()
    assert {host for host, _, _ in looks} == {MAIL_HOST[kind], TOKEN_HOST[kind]}
    assert {(idle, locks) for _, idle, locks in looks} == {(0, 0)}


@both
async def test_settings_that_change_during_a_read(town, kind):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in(kind)
    reached, go_on = threading.Event(), threading.Event()

    def hold(call):
        if "/messages/" in call.path:
            reached.set()
            go_on.wait(10)

    town.at.answers.append(hold)
    reading = asyncio.create_task(town.read(422))
    await asyncio.to_thread(reached.wait, 10)
    await town.signed_in(kind, folder="Records")
    go_on.set()
    assert (await reading)["detail"] == mailbox._CHANGED_MESSAGE
    assert await town.count(RequestImport) == 0


async def test_two_reads_in_a_row_add_each_message_once(town):
    # Two reads, one after the other. Other bytes at each read, and no Message-ID: only the id of
    # the service tells it. Both previews stay, and adding each one adds each message once.
    town.at.add("id-1", b"", ago(2))
    town.at.add("id-2", eml(2), ago(1))
    times = []

    def changing(call):
        if "/messages/id-1/" in call.path:
            times.append(call)
            raw = eml(1, message_id=False, words=f"Please send the plan. Copy {len(times)}")
            return Reply(200, raw)
        return None

    town.at.answers.append(changing)
    await town.signed_in()
    first, second = await town.read(), await town.read()
    assert first["counts"]["ready"] == second["counts"]["ready"] == 2
    assert (await town.add(first))["added"] == 2
    assert (await town.add(second))["added"] == 0
    assert await town.count(RecordsRequest) == 2


async def test_a_new_refresh_token_is_saved_at_once(town):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in()
    old = (await town.token())["refresh_token"]
    town.at.answers.append(lambda call: Reply(500) if call.host == GRAPH else None)
    await town.read(422)
    new = (await town.token())["refresh_token"]
    assert new != old and new in town.at.refresh
    # Not over a sign-in that somebody made or forgot in the meantime.
    grant = mail_sign_in.Grant
    async with session_factory() as session:
        await mail_sign_in.keep_newer(session, grant(old), grant("later"))
    assert (await town.token())["refresh_token"] == new
    await town.call("DELETE", "/mailbox")
    async with session_factory() as session:
        await mail_sign_in.keep_newer(session, grant(new), grant("later"))
    assert await town.token() is None


@both
async def test_a_401_in_the_middle_renews_once(town, kind):
    for number in range(3):
        town.at.add(f"id-{number}", eml(number), ago(1))
    await town.signed_in(kind)
    loads = []

    def end(call):
        if "/messages/" in call.path:
            loads.append(call)
            if len(loads) == 2:
                town.at.access.clear()

    town.at.answers.append(end)
    preview = await town.read()
    assert preview["counts"]["ready"] == 3 and preview["mailbox_left"] == 0

    # A second one ends the read. What came before is offered, and the rest stays.
    def end_each(call):
        if "/messages/" in call.path:
            loads.append(call)
            if len(loads) > 1:
                town.at.access.clear()

    loads.clear()
    town.at.answers[:] = [end_each]
    preview = await town.read()
    assert (preview["counts"]["ready"], preview["mailbox_left"]) == (1, 2)
    assert preview["message"].endswith(ENDED)
    assert (await town.call("GET", "/settings"))["mailbox"]["last_problem"] == ENDED
    day = (await town.settings()).mailbox_read_from
    await town.add(preview)
    assert (await town.settings()).mailbox_read_from == day
    town.at.answers.clear()
    assert (await town.read())["counts"]["ready"] == 2


@both
async def test_a_wider_permission_later_stops_the_read(town, kind):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in(kind)
    town.at.scope = f"{READ[kind]} https://graph.microsoft.com/Mail.Send"
    assert "can do more than read mail" in (await town.read(422))["detail"]
    assert town.at.mail_calls() == []
    town.at.scope = ""  # Left out means: the same as before.
    assert (await town.read())["counts"]["ready"] == 1


@both
async def test_busy_and_broken_answers(town, kind):
    for number in range(4):
        town.at.add(f"id-{number}", eml(number), ago(4 - number))
    await town.signed_in(kind)
    said = []

    def busy(call):
        if call.host == MAIL_HOST[kind] and not said:
            said.append(call)
            if kind == "google":
                return Reply.of({"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}, 403,
                                Retry_After="7")
            return Reply(429, b"", {"Retry-After": "7"})
        if "id-1" in call.path:  # This one never comes.
            return Reply(500)
        if "id-2" in call.path and len(said) == 1:
            said.append(call)
            return Reply(200, b"half of an answer", {}, True)
        return None

    town.at.answers.append(busy)
    preview = await town.read()
    assert 7 in town.clock.waits
    assert (preview["counts"]["ready"], preview["mailbox_left"]) == (3, 1)
    day = (await town.settings()).mailbox_read_from
    await town.add(preview)
    assert (await town.settings()).mailbox_read_from == day
    town.at.answers.clear()
    assert (await town.read())["counts"]["ready"] == 1


@both
async def test_the_time_of_a_read_has_an_end(town, kind):
    for number in range(3):
        town.at.add(f"id-{number}", eml(number), ago(1))
    await town.signed_in(kind)
    loads = []

    def slow(call):
        if "/messages/" in call.path:
            loads.append(call)
            if len(loads) == 2:
                town.clock.now += mail_read.READ_SECONDS

    town.at.answers.append(slow)
    preview = await town.read()
    assert (preview["counts"]["ready"], preview["mailbox_left"]) == (2, 1)
    assert mail_read.READ_SECONDS == 780


async def test_a_call_that_hangs_ends_with_the_time_of_the_job(town):
    go_on = threading.Event()
    town.at.answers.append(lambda call: go_on.wait(5) and None)
    async with mail_web.MailWeb(transport=town.at.transport).line(0.5) as line:
        with pytest.raises(MailCallError) as late:
            await line.post(f"https://{GOOGLE}/revoke", {"token": "x"}, once=True)
        go_on.set()
        assert late.value.reason == "time" and late.value.__context__ is None
        with pytest.raises(MailCallError):
            await line.post(f"https://{GOOGLE}/revoke", {"token": "x"}, once=True)
    assert len(town.at.calls) == 1


@pytest.mark.parametrize(("kind", "status", "body", "words", "reason"), [
    ("microsoft", 403, {},
     f"This account cannot open {BOX}. Ask your administrator for access to it.", "no-access"),
    ("microsoft", 404, {}, f"This account cannot open {BOX}.", "no-access"),
    ("google", 403, {"error": {"errors": [{"reason": "domainPolicy"}]}}, BLOCKED, "no-access"),
    ("google", 403, {}, f"This account cannot open {BOX}.", "no-access"),
    ("microsoft", 503, {}, "Townlight could not reach Microsoft. Try again later.",
     "no-connection"),
    ("microsoft", 200, ["odd"], "did not understand the answer from Microsoft", "other"),
    ("google", 400, {}, "did not understand the answer from Google", "other"),
])
async def test_a_mailbox_that_cannot_be_read(town, kind, status, body, words, reason):
    await town.signed_in(kind)
    town.at.answers.append(
        lambda call: Reply.of(body, status) if call.host == MAIL_HOST[kind] else None)
    assert words in (await town.read(422))["detail"]
    assert (await town.audit("request-pile-read-mailbox"))[-1]["reason"] == reason


@both
async def test_another_folder_and_a_folder_that_is_not_there(town, kind):
    town.at.add("id-1", eml(1), ago(1))
    town.at.add("id-2", eml(2), ago(1), folder="Records")
    await town.signed_in(kind, folder="records")
    preview = await town.read()
    assert preview["counts"]["rows"] == 1
    await town.add(preview)
    assert await town.count(RequestMailSeen) == 1
    await town.signed_in(kind, folder="Missing")
    assert (await town.read(422))["detail"] == (
        "Townlight did not find the folder Missing in this mailbox. Check its name.")


@both
async def test_a_message_that_cannot_be_opened_says_no_access(town, kind):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in(kind)
    town.at.answers.append(lambda call: Reply.of({}, 403)
                           if call.host == MAIL_HOST[kind] and "/messages/" in call.path
                           else None)
    assert (await town.read(422))["detail"] == (
        f"This account cannot open {BOX}. Ask your administrator for access to it.")
    assert (await town.audit("request-pile-read-mailbox"))[-1]["reason"] == "no-access"


@both
async def test_a_mid_read_no_access_keeps_what_came_before(town, kind):
    for number in (1, 2):
        town.at.add(f"id-{number}", eml(number), ago(3 - number))
    await town.signed_in(kind)
    loads = []

    def refuse_second(call):
        if call.host == MAIL_HOST[kind] and "/messages/" in call.path:
            loads.append(call)
            if len(loads) == 2:
                return Reply.of({}, 403)
        return None

    town.at.answers.append(refuse_second)
    preview = await town.read()
    assert (preview["counts"]["ready"], preview["mailbox_left"]) == (1, 1)
    sentence = f"This account cannot open {BOX}. Ask your administrator for access to it."
    assert preview["message"].endswith(sentence)
    assert (await town.call("GET", "/settings"))["mailbox"]["last_problem"] == sentence


async def test_a_blocked_google_message_says_the_admin_blocks(town):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in("google")
    town.at.answers.append(lambda call: Reply.of(
        {"error": {"errors": [{"reason": "domainPolicy"}]}}, 403)
        if call.host == GMAIL and "/messages/" in call.path else None)
    assert (await town.read(422))["detail"] == BLOCKED
    assert (await town.audit("request-pile-read-mailbox"))[-1]["reason"] == "no-access"


@both
async def test_too_much_mail_since_that_day(town, kind, monkeypatch):
    assert mail_read.MAX_IDS == 20_000
    monkeypatch.setattr(mail_read, "MAX_IDS", 5)
    for number in range(6):
        town.at.add(f"id-{number}", eml(number), ago(1))
    await town.signed_in(kind)
    assert (await town.read(422))["detail"] == (
        "There is too much mail since that date. Choose a later date.")
    assert (await town.audit("request-pile-read-mailbox"))[-1]["reason"] == "limit"
    del town.at.mail["id-0"]
    assert (await town.read())["counts"]["ready"] == 5


@both
async def test_the_first_day_and_how_it_moves(town, kind):
    today = mail_sign_in.town_today(await town.settings())
    view = await town.signed_in(kind)
    assert view["read_from"] == (today - timedelta(days=30)).isoformat()
    first = today - timedelta(days=60)
    view = await town.signed_in(kind, read_from=first.isoformat())
    assert view["read_from"] == first.isoformat()
    start = mail_sign_in.day_start(first, await town.settings())
    town.at.add("before", eml(1), start - timedelta(seconds=2))
    town.at.add("on it", eml(2), start)
    town.at.add("late", eml(3), ago(1))
    if kind == "google":
        town.at.mail["on-it"] = town.at.mail.pop("on it")
    preview = await town.read()
    assert preview["counts"]["rows"] == 2
    await town.add(preview)
    moved = (await town.settings()).mailbox_read_from
    assert moved == today - timedelta(days=7)
    # Moved into the folder later: still found.
    town.at.add("moved", eml(4), ago(5))
    old = await town.read()
    assert old["counts"]["ready"] == 1
    # A person sets the day back. The older preview does not take that away.
    await town.signed_in(kind, read_from=first.isoformat())
    await town.add(old)
    assert (await town.settings()).mailbox_read_from == first


async def test_mail_that_comes_during_the_read_holds_the_day(town):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in()
    day = (await town.settings()).mailbox_read_from

    def arrive(call):
        if "/messages/id-1/" in call.path:
            town.at.add("id-2", eml(2), ago(0))

    town.at.answers.append(arrive)
    await town.add(await town.read())
    assert (await town.settings()).mailbox_read_from == day
    assert (await town.read())["counts"]["ready"] == 1


async def test_a_change_of_the_time_zone_during_a_read(town):
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in()

    def change(call):
        if "/messages/" in call.path:
            async def later():
                async with session_factory() as session:
                    (await get_settings_row(session)).timezone = "America/Anchorage"
                    await session.commit()
            asyncio.run_coroutine_threadsafe(later(), loop).result(10)

    loop = asyncio.get_running_loop()
    town.at.answers.append(change)
    assert (await town.read(422))["detail"] == mailbox._SETTINGS_CHANGED_MESSAGE


# --- Secrets ------------------------------------------------------------------------------------


@both
async def test_no_secret_gets_out_in_any_failure(town, kind, caplog):  # Mark 19, with `town`.
    town.at.client_secret = town.at.secret("client") if kind == "google" else ""
    town.at.add("id-1", eml(1), ago(1))
    await town.signed_in(kind)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")

    def for_mail(reply):
        return lambda call: reply if call.host == MAIL_HOST[kind] else None

    for trouble in (
            lambda call: town.at.refuse("invalid_grant"), lambda call: Reply(500, b"x"),
            lambda call: Reply(200, b"{}" * 40, {}, True),
            lambda call: Reply(302, b"", {"Location": f"https://evil.example/{call.form}"}),
            for_mail(Reply(401)), for_mail(Reply(403)), for_mail(Reply(500)),
            for_mail(Reply(200, b"{" * 40, {}, True)), for_mail(Reply(200, b"junk"))):
        town.at.answers[:] = [trouble]
        await town.read(422)
        town.at.answers[:] = [trouble]
        view = await town.finish(await town.start(kind))
        assert view["state"] in ("failed", "ready")
    town.at.answers.clear()
    assert len(town.at.secrets) > 60
    # The check of `town` sees the log of the HTTP library for other calls.
    assert any(record.name.startswith("httpcore") for record in caplog.records)


async def test_no_error_carries_a_secret_with_it(town):  # Mark 19.
    token = town.at.secret("bearer")
    address = f"https://{GRAPH}/v1.0/users/{BOX}/messages/{town.at.secret('path')}/$value"
    for reply in (Reply(500), Reply(200, b"x" * 99, {}, True), Reply(302)):
        town.at.answers[:] = [lambda call, reply=reply: reply]
        async with town.web.line(3000) as line:
            for tried in (
                    line.get(address, token=token, headers={"Prefer": 'IdType="ImmutableId"'}),
                    line.post(f"https://{GOOGLE}/token", {"refresh_token": token}, once=True)):
                if reply.status == 500 and tried.__name__ == "post":
                    assert (await tried).status_code == 500  # One try, and its answer.
                    continue
                with pytest.raises(MailCallError) as caught:
                    await tried
                error = caught.value
                assert error.__cause__ is None and error.__context__ is None
                assert str(error) == ("refused" if reply.status == 302 else "no-connection")
    grant = mail_sign_in.Grant(token, token)
    assert token not in repr(grant)
    assert token not in repr(mail_web.Answer(200, httpx.Headers({"a": token}), token.encode()))
    await town.start()
    assert not any(secret in repr(town.desk._now) for secret in (
        town.desk._now.state, town.desk._now.nonce, town.desk._now.verifier))


async def test_a_wrong_request_does_not_repeat_the_secret(town):  # Mark 19.
    secret = town.at.secret("client")
    answer = await town.start("google", 422, client_secret=secret, extra="x")
    assert secret not in json.dumps(answer)
    answer = await town.start("google", 422, client_secret=[secret])
    assert secret not in json.dumps(answer)


@both
async def test_forget_removes_the_token_and_google_is_told(town, kind):  # Mark 20.
    await town.signed_in(kind)
    saved = (await town.token())["refresh_token"]
    seen = len(town.at.calls)
    view = await town.call("DELETE", "/mailbox")
    assert await town.token() is None
    assert view["configured"] is False and view["signed_in_as"] == ""
    assert (view["kind"], view["address"]) == (kind, BOX)
    calls = town.at.calls[seen:]
    if kind == "google":
        assert view["message"] == ("Sign-in forgotten on this PC. No mail was changed. Townlight "
                                   "also told Google to end the permission.")
        assert [(call.method, call.path, call.form) for call in calls] == [
            ("POST", "/revoke", {"token": saved})]
    else:
        assert view["message"] == (
            "Sign-in forgotten on this PC. No mail was changed. To remove Townlight's permission "
            "at Microsoft too, ask your administrator to delete the app registration.")
        assert calls == []
    assert (await town.audit("request-pile-forget-mailbox"))[0]["kind"] == kind
    assert (await town.read(422))["detail"].startswith("No mailbox login is saved.")


@pytest.mark.parametrize("trouble", [
    lambda call: Reply(400, b"{}"), lambda call: Reply(500), lambda call: Reply(200, b"xx", {}, True),
])
async def test_forget_when_google_cannot_be_told(town, trouble):  # Mark 20.
    await town.signed_in("google")
    states = []

    def look(call):
        states.append(asyncio.run_coroutine_threadsafe(town.token(), loop).result(10))
        return trouble(call)

    loop = asyncio.get_running_loop()
    town.at.answers.append(look)
    view = await town.call("DELETE", "/mailbox")
    assert states == [None]  # One call, and the token was gone before it.
    assert "But Townlight could not tell Google to end the permission." in view["message"]


async def test_forget_by_the_function_of_the_pile(town):
    """It has no route now, but it may not leave a token."""
    await town.signed_in()
    async with session_factory() as session:
        view = await service.forget_mailbox(session, actor=None, native_role="records-staff")
        await session.commit()
    assert view["configured"] is False and await town.token() is None


async def test_forget_google_by_the_function_of_the_pile_tells_google(town):  # Mark 20.
    await town.signed_in("google")
    saved = (await town.token())["refresh_token"]
    seen = len(town.at.calls)
    async with session_factory() as session:
        view = await service.forget_mailbox(session, actor=None, native_role="records-staff")
        await session.commit()
    assert view["configured"] is False and await town.token() is None
    assert view["message"] == ("Sign-in forgotten on this PC. No mail was changed. Townlight "
                               "also told Google to end the permission.")
    assert [(call.method, call.path, call.form) for call in town.at.calls[seen:]] == [
        ("POST", "/revoke", {"token": saved})]


async def test_the_key_of_this_pc_is_lost(town):  # A new sign-in helps, nothing else.
    await town.signed_in()
    async with session_factory() as session:
        settings = await get_settings_row(session)
        settings.mailbox_token = {**settings.mailbox_token, "ct": base64.b64encode(b"x").decode(),
                                  "v": 1}
        await session.commit()
    seen = len(town.at.calls)
    assert (await town.read(422))["detail"] == ENDED
    assert len(town.at.calls) == seen
    await town.signed_in()
    assert (await town.read())["counts"]["rows"] == 0


# --- Not broken ---------------------------------------------------------------------------------


async def test_a_town_without_a_sign_in_makes_no_call(town):  # Mark 22, with `outside`.
    view = (await town.call("GET", "/settings"))["mailbox"]
    assert view["kind"] == "imap" and view["configured"] is False
    await town.read(422)
    await town.call("DELETE", "/mailbox")
    await town.call("GET", f"/mailbox/sign-in/{uuid.uuid4()}", 404)
    assert town.at.calls == [] and town.desk._now is None
    assert (await town.settings()).mailbox_token is None


def test_the_guard_of_these_tests_works(monkeypatch):
    guard = mail_stand_in.Outside(monkeypatch)
    with pytest.raises(OSError):
        socket.create_connection(("192.0.2.1", 443), 1)
    with pytest.raises(OSError):
        socket.create_connection((LOGIN, 443), 1)
    assert guard.tried == ["192.0.2.1", LOGIN]


async def test_the_check_of_the_stand_in_works(town, caplog):
    """A mail call that is not GET fails the test, whoever makes it."""
    headers = {"Authorization": "Bearer x"}
    async with httpx.AsyncClient(transport=town.at.transport()) as client:
        await client.post(f"https://{GRAPH}/v1.0/users/x/messages/1/$value", headers=headers)
        await client.get(f"https://{GMAIL}/gmail/v1/users/me/drafts", headers=headers)
        await client.get(f"https://{LOGIN}/x")
    assert [fault.split(":")[0] for fault in town.at.faults()] == [
        "stand-in", "not GET", "without the immutable id", "outside of the list",
        "wrong token call"]
    # The HTTP library does write such things to the log when nobody keeps it quiet.
    assert any(secret in caplog.text for secret in town.at.secrets)
    caplog.clear()
    town.at.calls.clear()
    town.at.broken.clear()


def test_migration_037_up_down_and_up_again_with_old_rows(fresh_db):
    name = fresh_db.rsplit("/", 1)[1]
    assert _alembic(fresh_db, "upgrade", "036_records_website").returncode == 0
    engine = sa.create_engine(_ephemeral_db_sync_url(name), poolclass=sa.pool.NullPool)

    def run(statement):
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement))
            return [tuple(row) for row in result.all()] if result.returns_rows else None

    run("INSERT INTO request_pile_settings (id, singleton, rule_id, timezone, closed_dates,"
        " not_kept, open_weekdays, count_only_open_weekdays, version, mailbox_host, mailbox_port,"
        " mailbox_username, mailbox_folder, mailbox_password, mailbox_last_uid)"
        " VALUES (gen_random_uuid(), 1, 'CO', '', '[]', '[]', '[0]', false, 4, 'mail.example', 993,"
        " 'clerk', 'INBOX', '{\"v\": 1}', 41)")
    old = run("SELECT * FROM request_pile_settings")
    for command in (("upgrade", "037_mail_sign_in"), ("downgrade", "036_records_website"),
                    ("upgrade", "head")):
        done = _alembic(fresh_db, *command)
        assert done.returncode == 0, done.stderr
        assert [row[:len(old[0])] for row in run("SELECT * FROM request_pile_settings")] == old
    assert run("SELECT mailbox_kind, mailbox_shared, mailbox_token FROM request_pile_settings") == [
        ("imap", False, None)]
    for refused in ("SET mailbox_kind = 'other'", "SET mailbox_token = '{}'",
                    "SET mailbox_kind = NULL"):
        with pytest.raises(sa.exc.IntegrityError):
            run(f"UPDATE request_pile_settings {refused}")
    seen = "INSERT INTO request_mail_seen (mailbox_key, message_key) VALUES ('a', 'b')"
    run(seen)
    with pytest.raises(sa.exc.IntegrityError):
        run(seen)
    done = _alembic(fresh_db, "downgrade", "036_records_website")
    assert done.returncode != 0 and "repair forward" in done.stderr
    run("DELETE FROM request_mail_seen")
    run("UPDATE request_pile_settings SET mailbox_kind = 'google'")
    assert _alembic(fresh_db, "downgrade", "036_records_website").returncode != 0
    run("UPDATE request_pile_settings SET mailbox_kind = 'imap'")
    assert _alembic(fresh_db, "downgrade", "036_records_website").returncode == 0
    engine.dispose()


