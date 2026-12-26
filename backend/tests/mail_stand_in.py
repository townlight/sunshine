"""A small server on this computer that plays Microsoft and Google for the mailbox tests.

It writes down each call. `faults()` names each call that the program may never make: a mail call that
is not GET, a path outside of the short list, or a call without the right header. `Outside` stops and
writes down everything that tries to leave the computer. All names, mail and tokens are made up here.
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import httpcore
import httpx
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

LOGIN, GRAPH = "login.microsoftonline.com", "graph.microsoft.com"
GOOGLE, GMAIL = "oauth2.googleapis.com", "gmail.googleapis.com"
HOSTS = (LOGIN, GRAPH, GOOGLE, GMAIL)
TENANT = "11111111-2222-4333-8444-555555555555"
MS_CLIENT = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
GOOGLE_CLIENT = "123456-madeup.apps.googleusercontent.com"
BOX = "records@town.example"
# With signs that must be written in another way inside an address.
FOLDER_ID = "AAMk+Rec/ords="

_MAIL_PATHS = {
    GRAPH: [r"/v1\.0/users/[^/]+/mailFolders", r"/v1\.0/users/[^/]+/mailFolders/[^/]+/messages",
            r"/v1\.0/users/[^/]+/messages/[^/]+/\$value"],
    GMAIL: [r"/gmail/v1/users/me/labels", r"/gmail/v1/users/me/messages",
            r"/gmail/v1/users/me/messages/[^/]+"],
}


def certificate(directory):
    """One made-up root that signs itself for the four hosts. Returns (certificate, key)."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Townlight test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in HOSTS]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .sign(key, hashes.SHA256()))
    cert_path, key_path = directory / "cert.pem", directory / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    return cert_path, key_path


@dataclass
class Call:
    method: str
    host: str
    path: str
    query: dict
    headers: dict
    form: dict


@dataclass
class Mail:
    raw: bytes
    received: datetime
    folder: str = "Inbox"
    unread: bool = True


@dataclass
class Reply:
    status: int = 200
    body: bytes = b""
    headers: dict = field(default_factory=dict)
    cut_line: bool = False  # Send half of the answer and close.

    @classmethod
    def of(cls, data, status=200, **headers):
        return cls(status, json.dumps(data).encode(), {
            "Content-Type": "application/json",
            **{name.replace("_", "-"): value for name, value in headers.items()}})


class StandIn:
    def __init__(self, directory):
        self.calls: list[Call] = []
        self.mail: dict[str, Mail] = {}
        self.secrets: set[str] = set()
        self.page = 1000
        self.user = BOX
        self.scope = None  # None: exactly what was asked.
        self.claims = {}  # Changes to the ID token.
        self.rotate = True
        self.client_secret = ""
        self.refresh: set[str] = set()
        self.access: set[str] = set()
        self.answers = []  # Functions call -> Reply | None. The first reply is used.
        self.broken = []  # Errors in the stand-in itself.
        self._codes = {}
        cert, key = certificate(directory)
        self.cert = cert
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.load_cert_chain(cert, key)
        self._loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self._loop)
            self._server = self._loop.run_until_complete(
                asyncio.start_server(self._serve, "127.0.0.1", 0, ssl=self._tls))
            self.port = self._server.sockets[0].getsockname()[1]
            ready.set()
            self._loop.run_forever()
            for task in asyncio.all_tasks(self._loop):
                task.cancel()
            self._loop.run_until_complete(asyncio.sleep(0.01))
            self._loop.close()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        ready.wait(10)

    def stop(self):
        self._loop.call_soon_threadsafe(self._server.close)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)

    # -- What the tests use ----------------------------------------------------------------------

    def secret(self, kind):
        value = f"mark-{kind}-{secrets.token_urlsafe(18)}"
        self.secrets.add(value)
        return value

    def transport(self):
        """The real HTTP library with real TLS. Only the address of the computer is another one."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(self.cert)
        transport = httpx.AsyncHTTPTransport(verify=context, trust_env=False)
        transport._pool._network_backend = _Here(self, transport._pool._network_backend)
        return transport

    def add(self, key, raw, received, **more):
        self.mail[key] = Mail(raw, received, **more)

    def picture(self):
        return {key: (mail.raw, mail.folder, mail.unread) for key, mail in self.mail.items()}

    def mail_calls(self):
        return [call for call in self.calls if call.host in _MAIL_PATHS]

    def faults(self):
        found = list(self.broken)
        for call in self.calls:
            where = f"{call.method} {call.host}{call.path}"
            if call.host in _MAIL_PATHS:
                if call.method != "GET":
                    found.append(f"not GET: {where}")
                if not any(re.fullmatch(path, call.path) for path in _MAIL_PATHS[call.host]):
                    found.append(f"outside of the list: {where}")
                if call.host == GRAPH and call.headers.get("prefer") != 'IdType="ImmutableId"':
                    found.append(f"without the immutable id: {where}")
            elif call.method != "POST" or "authorization" in call.headers or call.query:
                found.append(f"wrong token call: {where}")
        return found

    def authorize(self, open_url, **change):
        """What the browser does at Microsoft or Google. Returns the address it comes back to."""
        url = urlsplit(open_url)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        self.secrets.update((query["state"], query["nonce"]))
        assert query["response_type"] == "code" and query["code_challenge_method"] == "S256"
        code = self.secret("code")
        self._codes[code] = query
        back = {"code": code, "state": query["state"], **change}
        return f"{query['redirect_uri']}?{urlencode({k: v for k, v in back.items() if v})}"

    # -- The server ------------------------------------------------------------------------------

    async def _serve(self, reader, writer):
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
                method, target, _version = head[0].split(" ")
                headers = {name.lower(): value.strip() for name, _, value in (
                    line.partition(":") for line in head[1:] if line)}
                body = await reader.readexactly(int(headers.get("content-length", 0)))
                path, _, query = target.partition("?")
                call = Call(
                    method, headers["host"], path,
                    {name: values[0] for name, values in parse_qs(query).items()}, headers,
                    {name: values[0] for name, values in parse_qs(body.decode()).items()})
                self.calls.append(call)
                try:
                    reply = await asyncio.to_thread(self._reply, call)
                except Exception as error:  # noqa: BLE001
                    self.broken.append(f"stand-in: {type(error).__name__}: {error}")
                    reply = Reply(599)
                lines = [f"HTTP/1.1 {reply.status} X", f"Content-Length: {len(reply.body)}",
                         f"Set-Cookie: s={self.secret('cookie')}",
                         *(f"{name}: {value}" for name, value in reply.headers.items())]
                writer.write("\r\n".join([*lines, "", ""]).encode())
                if reply.cut_line:
                    writer.write(reply.body[:len(reply.body) // 2])
                    await writer.drain()
                    break
                writer.write(reply.body)
                await writer.drain()
        except (EOFError, OSError, asyncio.CancelledError):
            pass
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    def _reply(self, call):
        for answer in list(self.answers):
            reply = answer(call)
            if reply is not None:
                return reply
        if call.host in (LOGIN, GOOGLE):
            return self._token(call)
        if call.headers.get("authorization", "").removeprefix("Bearer ") not in self.access:
            return Reply.of({"error": {"code": 401, "message": self.secret("401")}}, 401)
        return self._graph(call) if call.host == GRAPH else self._gmail(call)

    def refuse(self, error, status=400, **more):
        return Reply.of({"error": error, "error_description": self.secret("text"), **more}, status)

    def _token(self, call):
        form, google = call.form, call.host == GOOGLE
        for name in ("client_secret", "code_verifier"):
            if form.get(name):
                self.secrets.add(form[name])
        if google and call.path == "/revoke":
            known = form["token"] in self.refresh
            self.refresh.discard(form["token"])
            return Reply.of({}) if known else self.refuse("invalid_token")
        assert call.path == ("/token" if google else f"/{TENANT}/oauth2/v2.0/token")
        assert form["client_id"] == (GOOGLE_CLIENT if google else MS_CLIENT)
        if (form.get("client_secret") or "") != self.client_secret:
            return self.refuse("invalid_client", 401)
        reply = {"token_type": "Bearer", "expires_in": 3600}
        if form["grant_type"] == "authorization_code":
            asked = self._codes.pop(form["code"], None)
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if (asked is None or asked["redirect_uri"] != form["redirect_uri"]
                    or asked["code_challenge"] !=
                    base64.urlsafe_b64encode(digest).decode().rstrip("=")):
                return self.refuse("invalid_grant")
            asked_scope = asked["scope"]
            reply["id_token"] = self._id_token(asked, google)
        else:
            assert form["grant_type"] == "refresh_token"
            if form["refresh_token"] not in self.refresh:
                return self.refuse("invalid_grant")
            asked_scope = form.get("scope") or (
                "openid email https://www.googleapis.com/auth/gmail.readonly")
        if self.scope != "":
            reply["scope"] = asked_scope if self.scope is None else self.scope
        reply["access_token"] = self.secret("access")
        self.access.add(reply["access_token"])
        if form["grant_type"] == "authorization_code" or (self.rotate and not google):
            reply["refresh_token"] = self.secret("refresh")
            self.refresh.add(reply["refresh_token"])
        return Reply.of(reply)

    def _id_token(self, asked, google):
        claims = {"aud": asked["client_id"], "nonce": asked["nonce"],
                  "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp())}
        if google:
            claims |= {"iss": "https://accounts.google.com", "email": self.user,
                       "email_verified": True}
        else:
            claims |= {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "tid": TENANT,
                       "preferred_username": self.user}
        claims |= self.claims
        token = jwt.encode({name: value for name, value in claims.items() if value is not None},
                           secrets.token_hex(32), algorithm="HS256")
        self.secrets.add(token)
        return token

    def _folder_mail(self, folder, since):
        # Moved messages and equal times: the order in the answer is the one of `self.mail`.
        return [(key, mail) for key, mail in self.mail.items()
                if mail.folder == folder and mail.received >= since]

    def _graph(self, call):
        parts = [unquote(part) for part in call.path.split("/")[3:]]
        assert parts[0].casefold() == BOX
        if parts[1:] == ["mailFolders"]:
            entries = [{"id": "AAMkInbox", "displayName": "Posteingang"},
                       {"id": FOLDER_ID, "displayName": "Records"}]
            return self._ms_page(call, entries, 1)
        if parts[1] == "mailFolders":
            folder = {"inbox": "Inbox", FOLDER_ID: "Records"}[parts[2]]
            since = datetime.strptime(
                call.query["$filter"].removeprefix("receivedDateTime ge "),
                "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            found = self._folder_mail(folder, since)
            if call.query.get("$orderby") == "receivedDateTime":
                found.sort(key=lambda item: item[1].received)
            return self._ms_page(call, [
                {"id": key, "receivedDateTime": mail.received.strftime("%Y-%m-%dT%H:%M:%SZ")}
                for key, mail in found], min(self.page, int(call.query["$top"])))
        mail = self.mail.get(parts[2])
        if mail is None:
            return Reply.of({"error": {"code": "ErrorItemNotFound"}}, 404)
        return Reply(200, mail.raw, {"Content-Type": "text/plain"})

    def _ms_page(self, call, entries, size):
        start = int(call.query.get("$skip", 0))
        data = {"value": entries[start:start + size]}
        if start + size < len(entries):
            query = urlencode({**call.query, "$skip": start + size})
            data["@odata.nextLink"] = f"https://{GRAPH}{call.path}?{query}"
        return Reply.of(data)

    def _gmail(self, call):
        what = call.path.removeprefix("/gmail/v1/users/me/")
        if what == "labels":
            return Reply.of({"labels": [{"id": "INBOX", "name": "INBOX"},
                                        {"id": "Label_7", "name": "Records"}]})
        if what == "messages":
            folder = {"INBOX": "Inbox", "Label_7": "Records"}[call.query["labelIds"]]
            after = int(call.query["q"].removeprefix("after:"))
            found = self._folder_mail(folder, datetime.fromtimestamp(after, UTC))
            start = int(call.query.get("pageToken", 0))
            size = min(self.page, int(call.query["maxResults"]))
            data = {"resultSizeEstimate": len(found)}
            if found:
                data["messages"] = [{"id": key, "threadId": key} for key, _ in
                                    found[start:start + size]]
            if start + size < len(found):
                data["nextPageToken"] = str(start + size)
            return Reply.of(data)
        assert call.query["format"] == "raw"
        mail = self.mail.get(what.removeprefix("messages/"))
        if mail is None:
            return Reply.of({"error": {"code": 404}}, 404)
        return Reply.of({"id": what, "raw": base64.urlsafe_b64encode(mail.raw).decode()})


class _Here(httpcore.AsyncNetworkBackend):
    """Each of the four hosts is the stand-in. Everything else goes to the network, and `Outside`
    stops it there."""

    def __init__(self, stand_in, real):
        self._stand_in, self._real = stand_in, real

    async def connect_tcp(self, host, port, **options):
        if host in HOSTS and port == 443:
            host, port = "127.0.0.1", self._stand_in.port
        return await self._real.connect_tcp(host, port, **options)

    async def connect_unix_socket(self, path, **options):
        raise AssertionError("no")

    async def sleep(self, seconds):
        await self._real.sleep(seconds)


class Outside:
    """Stops and writes down each try to leave this computer, also when an error is swallowed."""

    def __init__(self, monkeypatch):
        self.tried = []
        self._resolved: set[str] = set()
        near = {"127.0.0.1", "127.0.0.2", "localhost", "::1", None, "",
                urlsplit(os.environ.get("DATABASE_URL", "")).hostname}
        connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
        lookup = socket.getaddrinfo

        def allowed(host):
            if isinstance(host, bytes):
                host = host.decode()
            if host in near or host in self._resolved:
                return
            self.tried.append(host)
            raise OSError("The tests do not leave this computer.")

        def check(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                allowed(address[0])

        def guarded_connect(sock, address):
            check(sock, address)
            return connect(sock, address)

        def guarded_connect_ex(sock, address):
            check(sock, address)
            return connect_ex(sock, address)

        def guarded_lookup(host, *more, **options):
            allowed(host)
            found = lookup(host, *more, **options)
            for family, _kind, _proto, _name, address in found:
                if family in (socket.AF_INET, socket.AF_INET6):
                    self._resolved.add(address[0])
            return found

        monkeypatch.setattr(socket.socket, "connect", guarded_connect)
        monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
        monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
