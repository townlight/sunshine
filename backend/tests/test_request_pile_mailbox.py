"""Read-only mailbox tests with a small fake IMAP server. Three database tests."""

import asyncio
import contextlib
import hashlib
import imaplib
import json
import logging
import smtplib
import socket
import ssl
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from townlight_records.models.audit import AuditLog
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestPileSettings,
)
from townlight_records.models.user import User
from townlight_records.request_pile import importing, mailbox
from townlight_records.request_pile.queries import get_settings_row, pile_lock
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

    def __init__(self, messages, *, uidvalidity=111, login_ok=True,
                 fail_body=(), fail_headers=()):
        self.messages = sorted(messages, key=lambda item: item[0])
        self.uidvalidity = uidvalidity
        self.login_ok = login_ok
        self.fail_body = set(fail_body)
        self.fail_headers = set(fail_headers)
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
        # On Linux a waiting accept() still takes one call after close(). Wake it first.
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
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
            elif "HEADER.FIELDS" in item:
                if uid in self.fail_headers:
                    self._send(conn, tag + b" OK done\r\n")
                    return
                headers = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                head = (
                    f"* {uid} FETCH (UID {uid} BODY[HEADER.FIELDS (FROM DATE SUBJECT MESSAGE-ID)] "
                    f"{{{len(headers)}}}\r\n"
                ).encode()
                self._send(conn, head + headers + b")\r\n" + tag + b" OK done\r\n")
            elif "BODY.PEEK[]" in item:
                if uid in self.fail_body:
                    self._send(conn, tag + b" OK done\r\n")
                    return
                head = f"* {uid} FETCH (UID {uid} BODY[] {{{len(raw)}}}\r\n".encode()
                self._send(conn, head + raw + b")\r\n" + tag + b" OK done\r\n")
            else:
                self._send(conn, tag + b" BAD fetch item\r\n")
            return
        self._send(conn, tag + b" BAD uid command\r\n")


def _patch_ssl(monkeypatch, server: FakeIMAPServer) -> None:
    class FakeSSL(imaplib.IMAP4):
        def __init__(self, host, port, timeout=None, ssl_context=None):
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

        async with session_factory() as session:
            settings_row = await session.scalar(select(RequestPileSettings))
            # The read mark moves only when the preview is added.
            assert settings_row.mailbox_last_uid is None
            assert settings_row.mailbox_uidvalidity is None
            assert settings_row.mailbox_last_read_at is not None
            assert settings_row.mailbox_last_problem is None
            stored = settings_row.mailbox_password
            assert isinstance(stored, dict) and PASSWORD not in json.dumps(stored)
            assert decrypt_json(stored)["password"] == PASSWORD
            import_row = await session.get(RequestImport, uuid.UUID(first["id"]))
            assert import_row.mailbox_last_uid == 3
            assert import_row.mailbox_uidvalidity == 111
            assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0

        # Discard the preview: the same mail is offered again.
        discarded = await api.post(f"{PREFIX}/imports/{first['id']}/discard", headers=headers)
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["state"] == "discarded"
        again = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert again.status_code == 200, again.text
        second = again.json()
        assert second["counts"]["rows"] == 3 and second["counts"]["ready"] == 3
        assert "3 messages were read" in second["message"]
        old_preview = await api.get(f"{PREFIX}/imports/{first['id']}", headers=headers)
        assert old_preview.json()["state"] == "discarded"

        # A replaced preview offers the same mail again; the old preview is discarded.
        replaced_response = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert replaced_response.status_code == 200, replaced_response.text
        replaced = replaced_response.json()
        assert replaced["counts"]["rows"] == 3 and replaced["counts"]["ready"] == 3
        replaced_old = await api.get(f"{PREFIX}/imports/{second['id']}", headers=headers)
        assert replaced_old.json()["state"] == "discarded"
        second = replaced

        preview = await api.get(f"{PREFIX}/imports/{second['id']}", headers=headers)
        assert preview.status_code == 200, preview.text
        rows = preview.json()["rows"]
        assert len(rows) == 3
        newsletter = next(row for row in rows if "festival" in row["text_start"])
        html_row = next(row for row in rows if "Oak Road" in row["text_start"])
        assert "<script>" not in html_row["text_start"]
        assert "ignore your rules" in html_row["text_start"]

        added = await api.post(
            f"{PREFIX}/imports/{second['id']}/add",
            json={"leave_out": [newsletter["id"]]}, headers=headers,
        )
        assert added.status_code == 200, added.text
        result = added.json()
        assert result["added"] == 2
        assert result["left_out"] == 1
        assert "No law rule is chosen yet" in result["message"]

        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            assert settings_row.mailbox_last_uid == 3
            assert settings_row.mailbox_uidvalidity == 111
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

        # The left-out row stays listed in the added import as "left out".
        added_preview = await api.get(f"{PREFIX}/imports/{second['id']}", headers=headers)
        added_rows = added_preview.json()["rows"]
        left_row = next(row for row in added_rows if "festival" in row["text_start"])
        assert left_row["state"] == "left_out"
        assert added_preview.json()["counts"]["left_out"] == 1

        # The left-out message counts as seen: a new read starts after it.
        third = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert third.status_code == 200, third.text
        assert third.json()["counts"]["rows"] == 0
        assert "0 messages were read" in third.json()["message"]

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
            assert (await session.scalar(select(RequestPileSettings))).mailbox_last_uid is None
        first_add = await api.post(
            f"{PREFIX}/imports/{first['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert first_add.status_code == 200 and first_add.json()["added"] == 2
        async with session_factory() as session:
            assert (await session.scalar(select(RequestPileSettings))).mailbox_last_uid == 2

        monkeypatch.setattr(mailbox, "MAX_MESSAGES_PER_CALL", 500)
        monkeypatch.setattr(mailbox, "MAX_BYTES_PER_CALL", len(raw3) + 10)
        second = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert second["counts"]["rows"] == 1 and second["mailbox_left"] == 1
        assert "1 message is left" in second["message"]
        second_add = await api.post(
            f"{PREFIX}/imports/{second['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert second_add.status_code == 200 and second_add.json()["added"] == 1
        monkeypatch.setattr(mailbox, "MAX_BYTES_PER_CALL", 24 * 1024 * 1024)
        third = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert third["counts"]["rows"] == 1 and third["mailbox_left"] == 0
        added = await api.post(
            f"{PREFIX}/imports/{third['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert added.status_code == 200 and added.json()["added"] == 1

        server.uidvalidity = 222
        server.messages = sorted([(1, raw1), (2, raw2), (3, raw3), (5, raw5), (10, raw4)])
        reset = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert reset.status_code == 200, reset.text
        body = reset.json()
        assert body["counts"]["rows"] == 5
        assert body["counts"]["already_here"] == 4
        assert body["counts"]["ready"] == 1
        assert body["mailbox_left"] == 0
        states = {row["position"]: row["state"] for row in body["rows"]}
        assert states[5] == "already_here"
        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            # Still the old mark until this preview is added.
            assert settings_row.mailbox_uidvalidity == 111
            assert settings_row.mailbox_last_uid == 4

        final_add = await api.post(
            f"{PREFIX}/imports/{body['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert final_add.status_code == 200
        assert final_add.json()["added"] == 1
        assert final_add.json()["already_here"] == 4
        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            assert settings_row.mailbox_uidvalidity == 222
            assert settings_row.mailbox_last_uid == 10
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


def _self_signed_cert(directory):
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    directory.mkdir(parents=True, exist_ok=True)
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - __import__("datetime").timedelta(days=1))
        .not_valid_after(now + __import__("datetime").timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


class TLSAttemptServer:
    """Real TLS IMAP server with a self-signed certificate, for the trust test."""

    def __init__(self, cert_path, key_path):
        self.connections = 0
        self.handshake_failures = 0
        self.commands: list[str] = []
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(5)
        self.port = self._socket.getsockname()[1]
        self._closed = False
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def stop(self):
        self._closed = True
        # On Linux a waiting accept() still takes one call after close(). Wake it first.
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        try:
            self._socket.close()
        except OSError:
            pass

    def _accept_loop(self):
        while not self._closed:
            try:
                raw, _ = self._socket.accept()
            except OSError:
                break
            self.connections += 1
            try:
                conn = self._context.wrap_socket(raw, server_side=True)
            except ssl.SSLError:
                self.handshake_failures += 1
                try:
                    raw.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            conn.sendall(b"* OK fake TLS IMAP ready\r\n")
            reader = conn.makefile("rb")
            while True:
                line = reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                self.commands.append(text)
                parts = text.split(" ")
                if len(parts) >= 2 and parts[1].upper() == "LOGIN":
                    conn.sendall(parts[0].encode() + b" OK done\r\n")
                elif len(parts) >= 2 and parts[1].upper() == "LOGOUT":
                    conn.sendall(parts[0].encode() + b" OK done\r\n")
                    break
                elif len(parts) >= 2:
                    conn.sendall(parts[0].encode() + b" BAD unexpected\r\n")
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


@pytest.mark.asyncio
async def test_mailbox_self_signed_server_is_refused_before_login(native_api, tmp_path):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    cert_path, key_path = _self_signed_cert(tmp_path / "tls")
    server = TLSAttemptServer(cert_path, key_path)
    try:
        saved = await api.put(
            f"{PREFIX}/mailbox",
            json={"host": "127.0.0.1", "port": server.port,
                  "username": "clerk@example.invalid", "folder": "INBOX",
                  "password": PASSWORD},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        failed = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert failed.status_code == 422, failed.text
        detail = failed.json()["detail"]
        assert detail == mailbox._TLS_MESSAGE
        assert "certificate" in detail.lower()
        assert PASSWORD not in failed.text
        deadline = time.monotonic() + 3
        while server.connections == 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert server.connections >= 1
        assert server.commands == []
        assert server.handshake_failures >= 1
        settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
        assert settings["mailbox"]["last_problem"] == detail
        assert PASSWORD not in json.dumps(settings)
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_too_large_is_a_problem_row_with_sender_subject_date(
    native_api, monkeypatch
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    big = _eml("Big Sender", "big@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
               "<big@example.org>", "Big file request",
               "Please send the long plan. " + ("x" * 4000))
    small = _eml("Small Sender", "small@example.org", "Mon, 23 Aug 2027 10:00:00 -0400",
                 "<small@example.org>", "Small request", "Send the short plan.")
    monkeypatch.setattr(mailbox, "MAX_BYTES_PER_CALL", len(big) - 1)
    server = FakeIMAPServer([(1, big), (2, small)])
    _patch_ssl(monkeypatch, server)
    try:
        read = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert read.status_code == 200, read.text
        body = read.json()
        assert body["counts"]["rows"] == 2
        assert body["counts"]["problem"] == 1
        assert body["counts"]["ready"] == 1
        problem = next(row for row in body["rows"] if row["state"] == "problem")
        assert problem["sender"] == "Big Sender"
        assert problem["contact"] == "big@example.org"
        assert problem["received_at"] and problem["received_at"].startswith("2027-08-23")
        assert "Big file request" in problem["problem"]
        assert "too large" in problem["problem"]
        header_fetches = [line for line in server.commands if "HEADER.FIELDS" in line]
        assert any(" 1 " in line for line in header_fetches)
        body_fetches = [line for line in server.commands if "BODY.PEEK[]" in line]
        assert not any(" 1 " in line for line in body_fetches)
        added = await api.post(
            f"{PREFIX}/imports/{body['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert added.status_code == 200
        assert added.json()["added"] == 1 and added.json()["problems"] == 1
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_failed_body_fetch_is_a_problem_or_stays_for_next_read(
    native_api, monkeypatch
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    raw1 = _eml("Ann One", "one@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
                "<one@example.org>", "One", "Send the plan for Alder Street.")
    raw2 = _eml("Ben Two", "two@example.org", "Mon, 23 Aug 2027 09:05:00 -0400",
                "<two@example.org>", "Two", "Send the budget for Oak Road.")
    server = FakeIMAPServer([(1, raw1), (2, raw2)], fail_body={1})
    _patch_ssl(monkeypatch, server)
    try:
        read = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert read.status_code == 200, read.text
        body = read.json()
        problem_rows = [row for row in body["rows"] if row["state"] == "problem"]
        assert len(problem_rows) == 1
        problem = problem_rows[0]
        assert problem["sender"] == "Ann One"
        assert "One" in (problem["problem"] or "")
        assert "did not send" in (problem["problem"] or "")
        ready_rows = [row for row in body["rows"] if row["state"] == "ready"]
        assert len(ready_rows) == 1 and ready_rows[0]["sender"] == "Ben Two"
    finally:
        server.stop()

    # A message the server does not give at all stays for the next read.
    server = FakeIMAPServer([(1, raw1), (2, raw2)], fail_body={1}, fail_headers={1})
    _patch_ssl(monkeypatch, server)
    try:
        read = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert read.status_code == 200, read.text
        body = read.json()
        assert body["counts"]["rows"] == 0
        assert body["mailbox_left"] == 2
        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            assert settings_row.mailbox_last_uid is None
        server.fail_body.clear()
        server.fail_headers.clear()
        retry = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert retry.status_code == 200, retry.text
        assert retry.json()["counts"]["rows"] == 2
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_save_resets_marks_and_asks_for_password_again(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        settings_row.mailbox_uidvalidity = 111
        settings_row.mailbox_last_uid = 7
        await session.commit()

    folder_change = await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "mail.example.invalid", "port": 993,
              "username": "clerk@example.invalid", "folder": "Sent Items", "password": None},
        headers=headers,
    )
    assert folder_change.status_code == 200, folder_change.text
    assert folder_change.json()["folder"] == "Sent Items"
    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert settings_row.mailbox_uidvalidity is None
        assert settings_row.mailbox_last_uid is None
        assert decrypt_json(settings_row.mailbox_password)["password"] == PASSWORD

    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        settings_row.mailbox_uidvalidity = 111
        settings_row.mailbox_last_uid = 7
        await session.commit()

    for change in (
        {"host": "new.example.invalid"},
        {"port": 1993},
        {"username": "other@example.invalid"},
    ):
        body = {"host": "mail.example.invalid", "port": 993,
                "username": "clerk@example.invalid", "folder": "Sent Items",
                "password": None, **change}
        refused = await api.put(f"{PREFIX}/mailbox", json=body, headers=headers)
        assert refused.status_code == 422, (change, refused.text)
        assert refused.json()["detail"] == "Enter the password again."
    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert settings_row.mailbox_host == "mail.example.invalid"
        assert settings_row.mailbox_port == 993
        assert settings_row.mailbox_username == "clerk@example.invalid"
        assert settings_row.mailbox_uidvalidity == 111
        assert settings_row.mailbox_last_uid == 7
        assert decrypt_json(settings_row.mailbox_password)["password"] == PASSWORD

    changed = await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "new.example.invalid", "port": 993,
              "username": "clerk@example.invalid", "folder": "Sent Items",
              "password": PASSWORD},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert settings_row.mailbox_uidvalidity is None
        assert settings_row.mailbox_last_uid is None

    for change in ({"port": 1993}, {"username": "other2@example.invalid"}):
        async with session_factory() as session:
            settings_row = await session.scalar(select(RequestPileSettings))
            settings_row.mailbox_uidvalidity = 222
            settings_row.mailbox_last_uid = 9
            await session.commit()
        body = {"host": "new.example.invalid", "port": 993,
                "username": "clerk@example.invalid", "folder": "Sent Items",
                "password": PASSWORD, **change}
        reset = await api.put(f"{PREFIX}/mailbox", json=body, headers=headers)
        assert reset.status_code == 200, (change, reset.text)
        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            assert settings_row.mailbox_uidvalidity is None
            assert settings_row.mailbox_last_uid is None


@pytest.mark.asyncio
async def test_mailbox_folder_name_is_quoted_and_encoded(native_api, monkeypatch):
    assert mailbox._imap_mailbox_name("Sent Items") == '"Sent Items"'
    assert mailbox._modified_utf7("Café") == "Caf&AOk-"
    assert mailbox._modified_utf7("Entwürfe") == "Entw&APw-rfe"
    assert mailbox._imap_mailbox_name("Café") == '"Caf&AOk-"'

    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    server = FakeIMAPServer([])
    _patch_ssl(monkeypatch, server)
    try:
        saved = await api.put(
            f"{PREFIX}/mailbox",
            json={"host": "mail.example.invalid", "port": 993,
                  "username": "clerk@example.invalid", "folder": "Sent Items",
                  "password": None},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        assert (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).status_code == 200
        assert any('EXAMINE "Sent Items"' in line for line in server.commands)
        saved = await api.put(
            f"{PREFIX}/mailbox",
            json={"host": "mail.example.invalid", "port": 993,
                  "username": "clerk@example.invalid", "folder": "Café",
                  "password": None},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        assert (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).status_code == 200
        assert any('EXAMINE "Caf&AOk-"' in line for line in server.commands)
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_mailbox_login_refusal_and_other_failure_texts(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    server = FakeIMAPServer([], login_ok=False)
    real_ssl = imaplib.IMAP4_SSL
    _patch_ssl(monkeypatch, server)
    try:
        failed = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert failed.status_code == 422
        detail = failed.json()["detail"]
        assert detail == mailbox._LOGIN_FAILED_MESSAGE
        assert "Microsoft 365" in detail and "Google" in detail and ".eml" in detail
        settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
        assert settings["mailbox"]["last_problem"] == detail
    finally:
        server.stop()

    monkeypatch.setattr(imaplib, "IMAP4_SSL", real_ssl)
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    saved = await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "127.0.0.1", "port": closed_port,
              "username": "clerk@example.invalid", "folder": "INBOX",
              "password": PASSWORD},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    other = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
    assert other.status_code == 422
    assert other.json()["detail"] == mailbox._FAILED_MESSAGE


@pytest.mark.asyncio
async def test_put_mailbox_validation_never_echoes_password(native_api, caplog):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    caplog.set_level(logging.DEBUG)
    secret = "S3cret-pass-91"
    bad = await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "mail.example.invalid", "port": 0,
              "username": "clerk@example.invalid", "folder": "INBOX", "password": secret},
        headers=headers,
    )
    assert bad.status_code == 422
    assert secret not in bad.text
    assert bad.json()["detail"] == (
        "The information sent was not valid. Check each field and try again."
    )
    extra = await api.put(
        f"{PREFIX}/mailbox",
        json={"host": "mail.example.invalid", "port": 993,
              "username": "clerk@example.invalid", "folder": "INBOX",
              "password": secret, "unknown": "field"},
        headers=headers,
    )
    assert extra.status_code == 422
    assert secret not in extra.text
    assert secret not in caplog.text


@pytest.mark.asyncio
async def test_old_mailbox_preview_does_not_move_another_folder_mark(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    inbox_msg = _eml("Ada Quill", "ada@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
                     "<inbox-old@example.org>", "Inbox request",
                     "Send the 2015 road plan for Alder Street.")
    server = FakeIMAPServer([(1, inbox_msg)], uidvalidity=111)
    _patch_ssl(monkeypatch, server)
    try:
        read = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert read.status_code == 200, read.text
        old_preview_id = read.json()["id"]
        changed = await api.put(
            f"{PREFIX}/mailbox",
            json={"host": "mail.example.invalid", "port": 993,
                  "username": "clerk@example.invalid", "folder": "Requests",
                  "password": None},
            headers=headers,
        )
        assert changed.status_code == 200, changed.text
        added = await api.post(
            f"{PREFIX}/imports/{old_preview_id}/add", json={"leave_out": []}, headers=headers
        )
        assert added.status_code == 200, added.text
        async with session_factory() as session:
            settings_row = await session.scalar(
                select(RequestPileSettings).execution_options(populate_existing=True)
            )
            assert settings_row.mailbox_folder == "Requests"
            assert settings_row.mailbox_uidvalidity is None
            assert settings_row.mailbox_last_uid is None

        requests_msg = _eml("Ben Two", "ben@example.org", "Mon, 23 Aug 2027 10:00:00 -0400",
                            "<requests-new@example.org>", "Requests folder message",
                            "Send the 2016 budget for Oak Road.")
        server.uidvalidity = 111
        server.messages = [(1, requests_msg)]
        second = await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)
        assert second.status_code == 200, second.text
        body = second.json()
        assert body["counts"]["rows"] == 1
        assert body["counts"]["ready"] == 1
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_old_mailbox_preview_never_replaces_a_newer_mark(native_api, monkeypatch):
    from types import SimpleNamespace

    from townlight_records.models.user import User
    from townlight_records.request_pile.importing import preview_import

    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    first_msg = _eml("Ann One", "one@example.org", "Mon, 23 Aug 2027 09:00:00 -0400",
                     "<newer-mark-1@example.org>", "First",
                     "Send the 2015 plan for Alder Street.")
    old_msg = _eml("Old Preview", "old@example.org", "Mon, 23 Aug 2027 08:00:00 -0400",
                   "<older-preview@example.org>", "Old",
                   "Send the 2016 budget for Oak Road.")
    newer_msg = _eml("New Upcoming", "up@example.org", "Mon, 23 Aug 2027 11:00:00 -0400",
                     "<newer-upcoming@example.org>", "Upcoming",
                     "Send the 2017 minutes for Pine Lane.")
    server = FakeIMAPServer([(10, first_msg)], uidvalidity=222)
    _patch_ssl(monkeypatch, server)
    try:
        first = (await api.post(f"{PREFIX}/imports/mailbox", json={}, headers=headers)).json()
        assert first["counts"]["rows"] == 1
        added = await api.post(
            f"{PREFIX}/imports/{first['id']}/add", json={"leave_out": []}, headers=headers
        )
        assert added.status_code == 200 and added.json()["added"] == 1
    finally:
        server.stop()

    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert (settings_row.mailbox_uidvalidity, settings_row.mailbox_last_uid) == (222, 10)
        assert settings_row.mailbox_last_read_at is not None
        user = await session.scalar(select(User).where(User.email == "records@example.invalid"))
        actor = SimpleNamespace(id=user.id, department_id=None)
        old_preview = await preview_import(
            session, [("old.eml", old_msg)], actor=actor, settings=settings_row,
            source_kind="mailbox", source_name="Mailbox INBOX",
            mailbox_last_uid=100, mailbox_uidvalidity=111,
            mailbox_host="mail.example.invalid", mailbox_port=993,
            mailbox_username="clerk@example.invalid", mailbox_folder="INBOX",
        )
        old_preview.created_at = settings_row.mailbox_last_read_at - timedelta(minutes=5)
        await session.commit()
        old_id = old_preview.id

    added_old = await api.post(
        f"{PREFIX}/imports/{old_id}/add", json={"leave_out": []}, headers=headers
    )
    assert added_old.status_code == 200, added_old.text
    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert (settings_row.mailbox_uidvalidity, settings_row.mailbox_last_uid) == (222, 10)

    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        user = await session.scalar(select(User).where(User.email == "records@example.invalid"))
        actor = SimpleNamespace(id=user.id, department_id=None)
        upcoming = await preview_import(
            session, [("up.eml", newer_msg)], actor=actor, settings=settings_row,
            source_kind="mailbox", source_name="Mailbox INBOX",
            mailbox_last_uid=12, mailbox_uidvalidity=222,
            mailbox_host="mail.example.invalid", mailbox_port=993,
            mailbox_username="clerk@example.invalid", mailbox_folder="INBOX",
        )
        await session.commit()
        upcoming_id = upcoming.id

    added_upcoming = await api.post(
        f"{PREFIX}/imports/{upcoming_id}/add", json={"leave_out": []}, headers=headers
    )
    assert added_upcoming.status_code == 200, added_upcoming.text
    async with session_factory() as session:
        settings_row = await session.scalar(
            select(RequestPileSettings).execution_options(populate_existing=True)
        )
        assert (settings_row.mailbox_uidvalidity, settings_row.mailbox_last_uid) == (222, 12)


@pytest.mark.asyncio
async def test_mailbox_parses_before_pile_lock_and_off_event_loop(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    raw = _eml("Ada Quill", "ada@example.com", "Mon, 23 Aug 2027 09:00:00 -0400",
               "<lock-test@example.com>", "Alder Street",
               "Please send the 2015 road plan for Alder Street.")
    server_result = {
        "messages": [("ada.eml", raw)], "problems": [],
        "checksums": [hashlib.sha256(raw).hexdigest()],
        "last_uid": 1, "uidvalidity": 111, "remaining": 0, "skipped": 0,
    }
    monkeypatch.setattr(mailbox, "_read_sync", lambda *args, **kwargs: server_result)
    started = threading.Event()
    release = threading.Event()
    main_thread = threading.get_ident()
    seen_threads: list[int] = []
    original = importing.read_file

    def slow_read(name, data, **kwargs):
        seen_threads.append(threading.get_ident())
        started.set()
        release.wait(10)
        return original(name, data, **kwargs)

    monkeypatch.setattr(importing, "read_file", slow_read)
    hold_session = session_factory()
    await pile_lock(hold_session)

    async def run_read():
        async with session_factory() as session:
            user = await session.scalar(select(User).limit(1))
            actor = SimpleNamespace(id=user.id, department_id=None)
            settings = await get_settings_row(session)
            import_row, remaining, message = await mailbox.read_mailbox(
                session, settings, actor=actor, native_role="records-staff",
            )
            await session.commit()
            return import_row, remaining, message

    task = asyncio.create_task(run_read())
    try:
        started_ok = await asyncio.to_thread(started.wait, 5)
        threads_seen = list(seen_threads)
        task_was_waiting = not task.done()
    finally:
        await hold_session.rollback()
        await hold_session.close()
        release.set()
    import_row, remaining, message = await asyncio.wait_for(task, timeout=20)
    assert started_ok, "mailbox parsing did not start before the pile lock was free"
    assert threads_seen and threads_seen[0] != main_thread
    assert task_was_waiting
    assert remaining == 0
    assert message.startswith("1 message was read")
    assert import_row.source_kind == "mailbox"
    async with session_factory() as session:
        rows = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.import_id == import_row.id)
        )).scalars().all()
        assert len(rows) == 1 and rows[0].state == "ready"


@pytest.mark.asyncio
async def test_mailbox_read_stops_when_the_time_zone_changes(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await _save_mailbox(api, headers)).status_code == 200
    raw = _eml("Ada Quill", "ada@example.com", "Mon, 23 Aug 2027 00:30:00 -0000",
               "<zone-test@example.com>", "Alder Street", "Please send the 2015 road plan.")
    zones = iter(["America/New_York", "America/Denver"])
    monkeypatch.setattr(mailbox, "effective_timezone", lambda settings: next(zones))
    monkeypatch.setattr(mailbox, "_read_sync", lambda *args, **kwargs: {
        "messages": [("ada.eml", raw)], "problems": [],
        "checksums": [hashlib.sha256(raw).hexdigest()],
        "last_uid": 1, "uidvalidity": 111, "remaining": 0, "skipped": 0,
    })
    async with session_factory() as session:
        settings = await get_settings_row(session)
        with pytest.raises(mailbox.MailboxError, match="settings were changed"):
            await mailbox.read_mailbox(
                session, settings, actor=SimpleNamespace(id=None, department_id=None),
                native_role="records-staff",
            )
        assert settings.mailbox_last_uid is None
        assert await session.scalar(select(func.count()).select_from(RequestImportRow)) == 0
