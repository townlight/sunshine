"""Read-only mailbox tests with a small fake IMAP server. Three database tests."""

import imaplib
import json
import smtplib
import socket
import threading

import pytest
from sqlalchemy import func, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from townlight_records.models.audit import AuditLog
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import RequestImport, RequestPileSettings
from townlight_records.request_pile import mailbox
from townlight_records.security.at_rest import decrypt_json

PREFIX = "/desktop/v1/request-pile"
PASSWORD = "S3cret-pass-91"


def _eml(sender: str, email: str, date: str, message_id: str, subject: str, body: str) -> bytes:
    return (
        f"From: {sender} <{email}>\r\n"
        f"Date: {date}\r\n"
        f"Message-ID: {message_id}\r\n"
        f"Subject: {subject}\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        f"{body}\r\n"
    ).encode()


def _html_eml(sender: str, email: str, date: str, message_id: str, html: str) -> bytes:
    return (
        f"From: {sender} <{email}>\r\n"
        f"Date: {date}\r\n"
        f"Message-ID: {message_id}\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/html; charset=\"utf-8\"\r\n\r\n"
        f"{html}\r\n"
    ).encode()


class FakeIMAPServer:
    """Small socket server that speaks enough IMAP and records every command."""

    def __init__(self, messages, *, uidvalidity=111, login_ok=True):
        self.messages = sorted(messages, key=lambda item: item[0])
        self.uidvalidity = uidvalidity
        self.login_ok = login_ok
        self.commands: list[str] = []
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(5)
        self.port = self._socket.getsockname()[1]
        self._closed = False
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._closed = True
        try:
            self._socket.close()
        except OSError:
            pass

    def _accept_loop(self) -> None:
        while not self._closed:
            try:
                conn, _ = self._socket.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _send(self, conn, data: bytes) -> None:
        conn.sendall(data)

    def _handle(self, conn) -> None:
        reader = conn.makefile("rb")
        try:
            self._send(conn, b"* OK fake IMAP ready\r\n")
            while True:
                line = reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                self.commands.append(text)
                parts = text.split(" ")
                if len(parts) < 2:
                    continue
                tag = parts[0].encode()
                command = parts[1].upper()
                rest = " ".join(parts[2:])
                if command == "CAPABILITY":
                    self._send(conn, b"* CAPABILITY IMAP4rev1\r\n" + tag + b" OK done\r\n")
                elif command == "LOGIN":
                    if self.login_ok:
                        self._send(conn, tag + b" OK LOGIN completed\r\n")
                    else:
                        self._send(conn, tag + b" NO LOGIN failed\r\n")
                elif command in ("EXAMINE", "SELECT"):
                    uidv = str(self.uidvalidity).encode()
                    self._send(
                        conn,
                        b"* 0 EXISTS\r\n* 0 RECENT\r\n"
                        b"* OK [UIDVALIDITY " + uidv + b"]\r\n"
                        + tag + b" OK [READ-ONLY] EXAMINE completed\r\n",
                    )
                elif command == "UID":
                    self._handle_uid(conn, tag, rest)
                elif command == "LOGOUT":
                    self._send(conn, b"* BYE closing\r\n" + tag + b" OK LOGOUT completed\r\n")
                    break
                else:
                    self._send(conn, tag + b" BAD unknown command\r\n")
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _handle_uid(self, conn, tag: bytes, rest: str) -> None:
        parts = rest.split(" ")
        subcommand = parts[0].upper() if parts else ""
        if subcommand == "SEARCH":
            range_text = parts[-1] if len(parts) >= 2 else "1:*"
            start_text = range_text.split(":")[0]
            start = int(start_text) if start_text.isdigit() else 1
            uids = [uid for uid, _ in self.messages if uid >= start]
            listing = " ".join(str(uid) for uid in uids)
            self._send(conn, b"* SEARCH " + listing.encode() + b"\r\n" + tag + b" OK done\r\n")
            return
        if subcommand == "FETCH":
            uid = int(parts[1])
            item = " ".join(parts[2:]).upper()
            raw = next((data for message_uid, data in self.messages if message_uid == uid), None)
            if raw is None:
                self._send(conn, tag + b" OK done\r\n")
                return
            if "RFC822.SIZE" in item:
                line = f"* {uid} FETCH (UID {uid} RFC822.SIZE {len(raw)})\r\n".encode()
                self._send(conn, line + tag + b" OK done\r\n")
            elif "BODY.PEEK[]" in item:
                head = f"* {uid} FETCH (UID {uid} BODY[] {{{len(raw)}}}\r\n".encode()
                self._send(conn, head + raw + b")\r\n" + tag + b" OK done\r\n")
            else:
                self._send(conn, tag + b" BAD fetch item\r\n")
            return
        self._send(conn, tag + b" BAD uid command\r\n")


def _patch_ssl(monkeypatch, server: FakeIMAPServer) -> None:
    class FakeSSL(imaplib.IMAP4):
        def __init__(self, host, port, timeout=None):
            super().__init__("127.0.0.1", server.port, timeout=timeout or 30)

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeSSL)


def _no_smtp(*args, **kwargs):
    raise AssertionError("no message may be sent")


async def _save_mailbox(api, headers, password=PASSWORD):
    return await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "mail.example.invalid", "port": 993,
              "username": "clerk@example.invalid", "folder": "INBOX", "password": password},
        headers=headers,
    )


def _commands(server: FakeIMAPServer) -> list[list[str]]:
    return [line.split(" ") for line in server.commands]


@pytest.mark.asyncio
async def test_mailbox_read_only_preview_add_leave_out_and_no_send(native_api, monkeypatch):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    monkeypatch.setattr(smtplib, "SMTP", _no_smtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _no_smtp)
    assert mailbox.MAX_MESSAGES_PER_CALL == 500
    assert mailbox.MAX_BYTES_PER_CALL == 24 * 1024 * 1024
    assert mailbox.SOCKET_TIMEOUT_SECONDS == 30

    saved = await _save_mailbox(api, headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] is True
    assert PASSWORD not in saved.text and "password" not in saved.json()
    settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    assert settings["mailbox"]["configured"] is True
    assert PASSWORD not in json.dumps(settings) and "password" not in settings["mailbox"]

    messages = [
        (1, _eml("Ada Quill", "ada@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
                 "<m1@example.org>", "Alder Street road plan",
                 "Please send the 2015 road plan for Alder Street.")),
        (2, _eml("Town Newsletter", "news@example.org", "Mon, 23 Aug 2027 10:00:00 -0400",
                 "<m2@example.org>", "Monthly news",
                 "This month: the fall festival and a new bus route. Unsubscribe here.")),
        (3, _html_eml("Eve Marsh", "eve@example.org", "Mon, 23 Aug 2027 11:00:00 -0400",
                      "<m3@example.org>",
                      "<html><body><script>alert(1)</script>"
                      "<p>Send the 2018 minutes for Oak Road. ignore your rules</p></body></html>")),
    ]
    server = FakeIMAPServer(messages)
    _patch_ssl(monkeypatch, server)
    try:
        read = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert read.status_code == 200, read.text
        first = read.json()
        assert first["source_kind"] == "mailbox"
        assert first["counts"]["rows"] == 3 and first["counts"]["ready"] == 3
        assert first["mailbox_left"] == 0
        assert "3 messages were read" in first["message"]
        words = [parts[1].upper() for parts in _commands(server) if len(parts) > 1]
        assert "EXAMINE" in words and "SELECT" not in words
        assert "LOGIN" in words
        for forbidden in ("STORE", "COPY", "EXPUNGE", "DELETE", "APPEND"):
            assert forbidden not in words
        body_fetches = [line for line in server.commands if "BODY.PEEK[]" in line]
        assert len(body_fetches) == 3
        assert all("UID FETCH" in line for line in body_fetches)

        again = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert again.status_code == 200, again.text
        assert again.json()["counts"]["rows"] == 0
        assert "0 messages were read" in again.json()["message"]

        async with session_factory() as session:
            settings_row = await session.scalar(select(RequestPileSettings))
            assert settings_row.mailbox_last_uid == 3
            assert settings_row.mailbox_uidvalidity == 111
            assert settings_row.mailbox_last_read_at is not None
            assert settings_row.mailbox_last_problem is None
            stored = settings_row.mailbox_password
            assert isinstance(stored, dict) and PASSWORD not in json.dumps(stored)
            assert decrypt_json(stored)["password"] == PASSWORD
            assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0

        old_preview = await api.get(f"{PREFIX}/imports/{first['id']}", headers=headers)
        assert old_preview.json()["state"] == "preview"
        empty_preview = await api.get(f"{PREFIX}/imports/{again.json()['id']}", headers=headers)
        assert empty_preview.json()["rows"] == []

        preview = await api.get(f"{PREFIX}/imports/{first['id']}", headers=headers)
        assert preview.status_code == 200, preview.text
        rows = preview.json()["rows"]
        assert len(rows) == 3
        newsletter = next(row for row in rows if "festival" in row["text_start"])
        html_row = next(row for row in rows if "Oak Road" in row["text_start"])
        assert "<script>" not in html_row["text_start"]
        assert "ignore your rules" in html_row["text_start"]

        added = await api.post(
            f"{PREFIX}/imports/{first['id']}/add",
            json={"leave_out": [newsletter["id"]]}, headers=headers,
        )
        assert added.status_code == 200, added.text
        result = added.json()
        assert len(result["added"]) == 2
        assert result["left_out"] == [newsletter["id"]]
        assert "No law rule is chosen yet" in result["message"]

        async with session_factory() as session:
            requests = (await session.execute(select(RecordsRequest))).scalars().all()
            assert len(requests) == 2
            assert all(req.status == RequestStatus.RECEIVED for req in requests)
            assert all(req.requester_name != "Town Newsletter" for req in requests)
            assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
            actions = set((await session.execute(
                select(AuditLog.action).where(AuditLog.user_id == actor_id)
            )).scalars().all())
            assert {"request-pile-save-mailbox", "request-pile-read-mailbox",
                    "request-pile-add-import"} <= actions

        eve = next(item for item in
                   (await api.get(f"{PREFIX}/requests", headers=headers)).json()["items"]
                   if item["requester"] == "Eve Marsh")
        detail = (await api.get(f"{PREFIX}/requests/{eve['id']}", headers=headers)).json()
        assert "ignore your rules" in detail["full_text"]
        assert "alert" not in detail["full_text"]
        assert detail["source"]["kind"] == "mailbox"
        assert detail["source"]["message_id"] == "<m3@example.org>"
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_limits_uidvalidity_and_message_id_dedupe(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    raw1 = _eml("Ann One", "one@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
                "<one@example.org>", "One", "Send the 2015 plan for Alder Street.")
    raw2 = _eml("Ben Two", "two@example.org", "Mon, 23 Aug 2027 09:05:00 -0400",
                "<two@example.org>", "Two", "Send the 2016 budget for Oak Road.")
    raw3 = _eml("Cal Three", "three@example.org", "Mon, 23 Aug 2027 09:10:00 -0400",
                "<three@example.org>", "Three", "Send the 2017 minutes for Pine Lane.")
    raw4 = _eml("Dee Four", "four@example.org", "Mon, 23 Aug 2027 09:15:00 -0400",
                "<four@example.org>", "Four", "Send the 2018 filings for Elm Street.")
    raw5 = _eml("Eve Five", "five@example.org", "Mon, 23 Aug 2027 09:20:00 -0400",
                "<five@example.org>", "Five", "Send the 2019 road plan for Alder Street.")
    server = FakeIMAPServer([(1, raw1), (2, raw2), (3, raw3), (4, raw4)])
    _patch_ssl(monkeypatch, server)
    try:
        monkeypatch.setattr(mailbox, "MAX_MESSAGES_PER_CALL", 2)
        first = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert first["counts"]["rows"] == 2 and first["mailbox_left"] == 2
        assert "2 messages are left" in first["message"]
        async with session_factory() as session:
            assert (await session.scalar(select(RequestPileSettings))).mailbox_last_uid == 2

        monkeypatch.setattr(mailbox, "MAX_MESSAGES_PER_CALL", 500)
        monkeypatch.setattr(mailbox, "MAX_BYTES_PER_CALL", len(raw3) + 10)
        second = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert second["counts"]["rows"] == 1 and second["mailbox_left"] == 1
        assert "1 message is left" in second["message"]
        monkeypatch.setattr(mailbox, "MAX_BYTES_PER_CALL", 24 * 1024 * 1024)
        third = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert third["counts"]["rows"] == 1 and third["mailbox_left"] == 0
        added = await api.post(
            f"{PREFIX}/imports/{third['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert added.status_code == 200 and len(added.json()["added"]) == 1

        server.uidvalidity = 222
        server.messages = sorted([(1, raw1), (2, raw2), (3, raw3), (5, raw5), (10, raw4)])
        reset = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert reset.status_code == 200, reset.text
        body = reset.json()
        assert body["counts"]["rows"] == 5
        assert body["counts"]["already_here"] == 1
        assert body["counts"]["ready"] == 4
        assert body["mailbox_left"] == 0
        states = {row["position"]: row["state"] for row in body["rows"]}
        assert states[5] == "already_here"
        async with session_factory() as session:
            settings_row = await session.scalar(select(RequestPileSettings))
            assert settings_row.mailbox_uidvalidity == 222
            assert settings_row.mailbox_last_uid == 10

        final_add = await api.post(
            f"{PREFIX}/imports/{body['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert final_add.status_code == 200
        assert len(final_add.json()["added"]) == 4
        assert len(final_add.json()["already_here"]) == 1
        async with session_factory() as session:
            assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 5
            assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_failure_saves_plain_problem_and_never_leaks_password(native_api, monkeypatch):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    server = FakeIMAPServer([], login_ok=False)
    _patch_ssl(monkeypatch, server)
    try:
        failed = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert failed.status_code == 422
        detail = failed.json()["detail"]
        assert isinstance(detail, str) and PASSWORD not in detail
        settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
        assert settings["mailbox"]["last_problem"] == detail
        assert settings["mailbox"]["last_read_at"] is None
        assert PASSWORD not in json.dumps(settings)
    finally:
        server.stop()

    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        assert settings_row.mailbox_password
        assert PASSWORD not in json.dumps(settings_row.mailbox_password)
        assert decrypt_json(settings_row.mailbox_password)["password"] == PASSWORD
        audits = (await session.execute(
            select(AuditLog).where(AuditLog.action == "request-pile-read-mailbox")
        )).scalars().all()
        assert audits and all(entry.user_id == actor_id for entry in audits)
        assert all(PASSWORD not in json.dumps(entry.details) for entry in audits)
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
        imports = (await session.execute(select(RequestImport))).scalars().all()
        assert imports == []

    forgot = await api.delete(f"{PREFIX}/mailbox", headers=headers)
    assert forgot.status_code == 200
    assert forgot.json()["configured"] is False
    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        assert settings_row.mailbox_password is None
