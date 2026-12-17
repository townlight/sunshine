"""Microsoft 365 mail connector (Microsoft Graph, app-only).

Uses the ``Mail.Read`` application permission, limited by Exchange RBAC for
Applications to the mailboxes an administrator chooses.

- Walk ``/users/{mailbox}/mailFolders/{folder}/messages/delta`` following
  ``@odata.nextLink`` and saving ``@odata.deltaLink`` as the sync cursor
- Skip messages removed from the mailbox (the ``@removed`` facet)
- Discover attachments (``hasAttachments``) through
  ``/users/{mailbox}/messages/{id}/attachments`` and fetch ``fileAttachment``
  content from ``contentBytes``
- Fetch message MIME via ``.../messages/{id}/$value`` so downstream ingestion
  receives the same ``message/rfc822`` document shape as the IMAP connector

A 410 Gone / ``resyncRequired`` response on a saved delta cursor restarts that
mailbox from a full delta sync.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import time
from datetime import datetime
from urllib.parse import quote, unquote

from townlight_records.connectors.base import (
    BaseConnector,
    DiscoveredRecord,
    FetchedDocument,
    HealthCheckResult,
    HealthStatus,
)
from townlight_records.connectors.imap_email import is_attachment_safe
from townlight_records.connectors.m365_auth import (
    GRAPH_BASE_URL,
    GraphClient,
    M365TokenProvider,
    graph_error_message,
)
from townlight_records.schemas.connectors.m365_mail import M365MailConfig

logger = logging.getLogger(__name__)


class _ResyncRequired(Exception):
    """Internal signal that a saved delta cursor must be discarded."""


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _safe_subject(subject: str) -> str:
    cleaned = subject.replace("/", "-").replace("\\", "-").strip()
    return cleaned[:80] or "message"


def _file_type(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"


class M365MailConnector(BaseConnector):
    """Connector for Microsoft 365 mailboxes via Microsoft Graph."""

    def __init__(self, config: dict | M365MailConfig) -> None:
        if isinstance(config, dict):
            cfg = M365MailConfig(**config)
            super().__init__(config)
        else:
            cfg = config
            super().__init__(config.model_dump())
        self._cfg = cfg
        self._tokens = M365TokenProvider(cfg.tenant_id, cfg.client_id, cfg.client_secret)
        self._client: GraphClient | None = None
        self._authenticated = False
        self._cursors: dict[str, str] = {}
        self.delta_link: str | None = None
        self.last_error: str | None = None

    @property
    def connector_type(self) -> str:
        return "m365_mail"

    def _ensure_authenticated(self) -> None:
        if not self._authenticated or self._client is None:
            raise RuntimeError("M365MailConnector: call authenticate() before using the connector")

    # ── Cursor handling ────────────────────────────────────────────────────

    def set_cursor(self, cursor: str | None) -> None:
        """Load a saved delta cursor (JSON map of mailbox -> deltaLink)."""
        self._cursors = {}
        self.delta_link = cursor or None
        if not cursor:
            return
        try:
            payload = json.loads(cursor)
        except (ValueError, TypeError):
            logger.warning("M365MailConnector: ignoring unreadable sync cursor")
            return
        if not isinstance(payload, dict):
            return
        mailboxes = payload.get("mailboxes")
        if isinstance(mailboxes, dict):
            for mailbox, link in mailboxes.items():
                if isinstance(mailbox, str) and isinstance(link, str):
                    self._cursors[mailbox] = link

    def get_cursor(self) -> str | None:
        return self.delta_link

    # ── Authentication ─────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            await self._tokens.get_token()
            self._client = GraphClient(self._tokens)
            self._authenticated = True
            self.last_error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self._authenticated = False
            self._client = None
            self.last_error = self._tokens.scrub(str(exc))
            logger.error("M365MailConnector authentication failed: %s", self.last_error)
            return False

    # ── Graph helpers ──────────────────────────────────────────────────────

    def _folder_url(self, mailbox: str) -> str:
        return (
            f"{GRAPH_BASE_URL}/users/{quote(mailbox, safe='')}"
            f"/mailFolders/{quote(self._cfg.folder, safe='')}"
        )

    def _initial_delta_url(self, mailbox: str) -> str:
        return f"{self._folder_url(mailbox)}/messages/delta"

    async def _fetch_delta_pages(
        self,
        url: str,
        *,
        allow_resync: bool,
        max_items: int,
    ) -> tuple[list[dict], str | None, bool]:
        """Follow nextLink pages. Returns (items, deltaLink, completed)."""
        assert self._client is not None
        items: list[dict] = []
        next_url: str | None = url
        delta_link: str | None = None
        completed = True
        while next_url:
            response = await self._client.get(next_url)
            if response.status_code == 410:
                if allow_resync:
                    raise _ResyncRequired
                raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
            if response.status_code >= 400:
                raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
            data = response.json()
            error = data.get("error") if isinstance(data, dict) else None
            if isinstance(error, dict) and error.get("code") == "resyncRequired":
                if allow_resync:
                    raise _ResyncRequired
                raise RuntimeError(
                    f"Mail delta resync required and full resync failed: {error.get('message', '')}"
                )
            page_items = data.get("value", []) if isinstance(data, dict) else []
            for item in page_items:
                if len(items) >= max_items:
                    completed = False
                    break
                items.append(item)
            if not completed:
                delta_link = None
                break
            next_url = data.get("@odata.nextLink") if isinstance(data, dict) else None
            delta_link = data.get("@odata.deltaLink") if isinstance(data, dict) else None
            if not next_url:
                break
        return items, delta_link, completed

    async def _list_attachments(self, mailbox: str, message_id: str) -> list[dict]:
        assert self._client is not None
        url: str | None = (
            f"{GRAPH_BASE_URL}/users/{quote(mailbox, safe='')}"
            f"/messages/{quote(message_id, safe='')}/attachments"
        )
        attachments: list[dict] = []
        while url:
            response = await self._client.get(url)
            if response.status_code >= 400:
                raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
            data = response.json()
            page = data.get("value", []) if isinstance(data, dict) else []
            attachments.extend(item for item in page if isinstance(item, dict))
            url = data.get("@odata.nextLink") if isinstance(data, dict) else None
        return attachments

    # ── Connector protocol ─────────────────────────────────────────────────

    async def discover(self) -> list[DiscoveredRecord]:
        self._ensure_authenticated()
        records: list[DiscoveredRecord] = []
        new_cursors: dict[str, str] = {}
        folder = self._cfg.folder

        for mailbox in self._cfg.mailbox_addresses:
            if len(records) >= self._cfg.max_messages:
                if mailbox in self._cursors:
                    new_cursors[mailbox] = self._cursors[mailbox]
                continue
            initial_url = self._initial_delta_url(mailbox)
            saved_url = self._cursors.get(mailbox)
            remaining = self._cfg.max_messages - len(records)
            try:
                messages, delta_link, completed = await self._fetch_delta_pages(
                    saved_url or initial_url,
                    allow_resync=bool(saved_url),
                    max_items=remaining,
                )
            except _ResyncRequired:
                logger.warning(
                    "Mail delta resync required for mailbox %s; starting full sync",
                    mailbox,
                )
                self._cursors.pop(mailbox, None)
                messages, delta_link, completed = await self._fetch_delta_pages(
                    initial_url,
                    allow_resync=False,
                    max_items=remaining,
                )

            truncated = not completed
            for message in messages:
                if not isinstance(message, dict):
                    continue
                if "@removed" in message or "deleted" in message:
                    logger.debug("Mail: skipping removed message %s", message.get("id"))
                    continue
                message_id = message.get("id")
                if not message_id:
                    continue
                if len(records) >= self._cfg.max_messages:
                    truncated = True
                    break
                subject = str(message.get("subject") or "(no subject)")
                from_address = str(
                    ((message.get("from") or {}).get("emailAddress") or {}).get("address") or ""
                )
                received_at = _parse_datetime(
                    message.get("receivedDateTime") or message.get("sentDateTime")
                )
                subject_slug = _safe_subject(subject)
                message_path = (
                    f"m365mail://{quote(mailbox, safe='')}/{quote(folder, safe='')}"
                    f"/messages/{quote(str(message_id), safe='')}"
                    f"/{quote(subject_slug, safe='')}.eml"
                )
                records.append(
                    DiscoveredRecord(
                        source_path=message_path,
                        filename=f"{subject_slug}.eml",
                        file_type="message/rfc822",
                        file_size=int(message.get("size") or 0),
                        last_modified=received_at,
                        metadata={
                            "subject": subject,
                            "from": from_address,
                            "received_at": message.get("receivedDateTime"),
                            "message_id": str(message_id),
                            "mailbox": mailbox,
                            "folder": folder,
                            "internet_message_id": message.get("internetMessageId"),
                        },
                    )
                )

                if not self._cfg.include_attachments or not message.get("hasAttachments"):
                    continue
                attachments = await self._list_attachments(mailbox, str(message_id))
                for attachment in attachments:
                    att_type = str(attachment.get("@odata.type") or "")
                    if att_type and not att_type.endswith("#microsoft.graph.fileAttachment"):
                        continue
                    attachment_id = attachment.get("id")
                    attachment_name = attachment.get("name")
                    if not attachment_id or not attachment_name:
                        continue
                    content_type = str(attachment.get("contentType") or "application/octet-stream")
                    size = int(attachment.get("size") or 0)
                    safe, reason = is_attachment_safe(str(attachment_name), content_type, size)
                    if not safe:
                        logger.warning(
                            "Rejected Microsoft 365 attachment: %s (%s) — %s",
                            attachment_name,
                            content_type,
                            reason,
                        )
                        continue
                    if len(records) >= self._cfg.max_messages:
                        truncated = True
                        break
                    attachment_path = (
                        f"{message_path[: -len(quote(subject_slug, safe='') + '.eml')]}"
                        f"attachments/{quote(str(attachment_id), safe='')}"
                        f"/{quote(str(attachment_name), safe='')}"
                    )
                    records.append(
                        DiscoveredRecord(
                            source_path=attachment_path,
                            filename=str(attachment_name),
                            file_type=_file_type(str(attachment_name)),
                            file_size=size,
                            last_modified=received_at,
                            metadata={
                                "content_type": content_type,
                                "email_subject": subject,
                                "email_from": from_address,
                                "mailbox": mailbox,
                                "folder": folder,
                                "message_id": str(message_id),
                                "attachment_id": str(attachment_id),
                            },
                        )
                    )
                if truncated:
                    break
            if delta_link and not truncated:
                new_cursors[mailbox] = delta_link
            elif mailbox in self._cursors:
                new_cursors[mailbox] = self._cursors[mailbox]

        self._cursors = new_cursors
        self.delta_link = json.dumps({"v": 1, "mailboxes": self._cursors}, sort_keys=True)
        logger.info("M365 mail discover: %d record(s) found", len(records))
        return records

    def _parse_source_path(self, source_path: str) -> tuple[str, str, str, str, str | None]:
        """Return (mailbox, folder, message_id, kind, tail). kind is message|attachment."""
        if not source_path.startswith("m365mail://"):
            raise ValueError(f"Invalid Microsoft 365 mail source path: {source_path}")
        parts = source_path[len("m365mail://") :].split("/")
        if len(parts) < 4 or parts[2] != "messages":
            raise ValueError(f"Invalid Microsoft 365 mail source path: {source_path}")
        mailbox = unquote(parts[0])
        folder = unquote(parts[1])
        message_id = unquote(parts[3])
        if len(parts) >= 6 and parts[4] == "attachments":
            filename = unquote(parts[6]) if len(parts) > 6 else None
            return mailbox, folder, message_id, "attachment", (unquote(parts[5]), filename)
        filename = unquote(parts[4]) if len(parts) > 4 else f"{message_id[:80]}.eml"
        return mailbox, folder, message_id, "message", filename

    async def fetch(self, source_path: str) -> FetchedDocument:
        self._ensure_authenticated()
        assert self._client is not None
        mailbox, folder, message_id, kind, tail = self._parse_source_path(source_path)

        if kind == "message":
            filename = tail or f"{message_id[:80]}.eml"
            url = (
                f"{GRAPH_BASE_URL}/users/{quote(mailbox, safe='')}"
                f"/messages/{quote(message_id, safe='')}/$value"
            )
            response = await self._client.get(url, headers={"Accept": "message/rfc822"})
            if response.status_code == 404:
                raise FileNotFoundError(f"Microsoft 365 message not found: {source_path}")
            if response.status_code >= 400:
                raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
            content = response.content
            if len(content) > self._cfg.max_response_bytes:
                raise RuntimeError(
                    f"Fetch response size {len(content)} exceeds "
                    f"max_response_bytes={self._cfg.max_response_bytes}"
                )
            return FetchedDocument(
                source_path=source_path,
                filename=filename,
                file_type="message/rfc822",
                content=content,
                file_size=len(content),
                metadata={
                    "mailbox": mailbox,
                    "folder": folder,
                    "message_id": message_id,
                    "source": "m365_mail",
                },
            )

        attachment_id, filename = tail  # type: ignore[misc]
        url = (
            f"{GRAPH_BASE_URL}/users/{quote(mailbox, safe='')}"
            f"/messages/{quote(message_id, safe='')}"
            f"/attachments/{quote(str(attachment_id), safe='')}"
        )
        response = await self._client.get(url)
        if response.status_code == 404:
            raise FileNotFoundError(f"Microsoft 365 attachment not found: {source_path}")
        if response.status_code >= 400:
            raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("Microsoft Graph attachment response was not JSON") from exc
        att_type = str(payload.get("@odata.type") or "")
        if att_type and not att_type.endswith("#microsoft.graph.fileAttachment"):
            raise RuntimeError(f"Microsoft 365 attachment {attachment_id} is not a fileAttachment")
        encoded = payload.get("contentBytes")
        if not isinstance(encoded, str):
            encoded = None
        if not encoded:
            raise RuntimeError(f"Microsoft 365 attachment {attachment_id} has no contentBytes")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RuntimeError(
                f"Microsoft 365 attachment {attachment_id} contentBytes is not valid base64"
            ) from exc

        actual_name = str(payload.get("name") or filename or f"{attachment_id}.bin")
        content_type = str(payload.get("contentType") or "application/octet-stream")
        safe, reason = is_attachment_safe(actual_name, content_type, len(content))
        if not safe:
            raise ValueError(f"Attachment {actual_name} rejected: {reason}")
        if len(content) > self._cfg.max_response_bytes:
            raise RuntimeError(
                f"Fetch response size {len(content)} exceeds "
                f"max_response_bytes={self._cfg.max_response_bytes}"
            )
        return FetchedDocument(
            source_path=source_path,
            filename=actual_name,
            file_type=_file_type(actual_name),
            content=content,
            file_size=len(content),
            metadata={
                "content_type": content_type,
                "mailbox": mailbox,
                "folder": folder,
                "message_id": message_id,
                "attachment_id": str(attachment_id),
                "source": "m365_mail",
            },
        )

    async def health_check(self) -> HealthCheckResult:
        self._ensure_authenticated()
        assert self._client is not None
        start = time.monotonic()
        try:
            response = await self._client.get(
                self._folder_url(self._cfg.mailbox_addresses[0]),
                bypass_retry=True,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            if response.status_code < 400:
                return HealthCheckResult(
                    status=HealthStatus.HEALTHY,
                    latency_ms=latency_ms,
                )
            return HealthCheckResult(
                status=HealthStatus.FAILED,
                latency_ms=latency_ms,
                error_message=graph_error_message(response, scrub=self._tokens.scrub),
            )
        except Exception as exc:  # noqa: BLE001
            latency_ms = int((time.monotonic() - start) * 1000)
            return HealthCheckResult(
                status=HealthStatus.UNREACHABLE,
                latency_ms=latency_ms,
                error_message=self._tokens.scrub(str(exc)),
            )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
