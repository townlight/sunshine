"""SharePoint document library connector (Microsoft Graph, app-only).

Uses Microsoft Graph with the ``Sites.Selected`` application permission:

- Resolve each configured site URL to a site id
- List the site's document libraries (drives)
- Walk ``/drives/{drive-id}/root/delta`` following ``@odata.nextLink`` and
  saving ``@odata.deltaLink`` as the incremental sync cursor
- Skip deleted items (the ``deleted`` facet) and folders
- Download file bytes from ``/drives/{drive-id}/items/{item-id}/content``

A 410 Gone / ``resyncRequired`` response on a saved delta cursor restarts that
drive from a full delta sync.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from urllib.parse import quote, unquote, urlsplit

from townlight_records.connectors.base import (
    BaseConnector,
    DiscoveredRecord,
    FetchedDocument,
    HealthCheckResult,
    HealthStatus,
)
from townlight_records.connectors.m365_auth import (
    GRAPH_BASE_URL,
    GraphClient,
    M365TokenProvider,
    graph_error_message,
)
from townlight_records.schemas.connectors.sharepoint import SharePointConfig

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


def _file_type(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"


class SharePointConnector(BaseConnector):
    """Connector for SharePoint Online document libraries via Microsoft Graph."""

    def __init__(self, config: dict | SharePointConfig) -> None:
        if isinstance(config, dict):
            cfg = SharePointConfig(**config)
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
        return "sharepoint"

    def _ensure_authenticated(self) -> None:
        if not self._authenticated or self._client is None:
            raise RuntimeError(
                "SharePointConnector: call authenticate() before using the connector"
            )

    # ── Cursor handling ────────────────────────────────────────────────────

    def set_cursor(self, cursor: str | None) -> None:
        """Load a saved delta cursor (JSON map of drive id -> deltaLink)."""
        self._cursors = {}
        self.delta_link = cursor or None
        if not cursor:
            return
        try:
            payload = json.loads(cursor)
        except (ValueError, TypeError):
            logger.warning("SharePointConnector: ignoring unreadable sync cursor")
            return
        if not isinstance(payload, dict):
            return
        drives = payload.get("drives")
        if isinstance(drives, dict):
            for drive_id, link in drives.items():
                if isinstance(drive_id, str) and isinstance(link, str):
                    self._cursors[drive_id] = link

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
            logger.error("SharePointConnector authentication failed: %s", self.last_error)
            return False

    # ── Graph helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _site_graph_url(site_url: str) -> str:
        parsed = urlsplit(site_url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.strip("/")
        if path:
            return f"{GRAPH_BASE_URL}/sites/{host}:/{quote(path, safe='/')}"
        return f"{GRAPH_BASE_URL}/sites/{host}:/"

    @staticmethod
    def _initial_delta_url(drive_id: str) -> str:
        return f"{GRAPH_BASE_URL}/drives/{quote(drive_id, safe='')}/root/delta"

    async def _resolve_site(self, site_url: str) -> dict:
        assert self._client is not None
        response = await self._client.get(self._site_graph_url(site_url))
        if response.status_code == 404:
            raise RuntimeError(
                f"SharePoint site not found or not granted to this app: {site_url} "
                "(grant Sites.Selected permission for this site)"
            )
        if response.status_code >= 400:
            raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
        data = response.json()
        if not isinstance(data, dict) or not data.get("id"):
            raise RuntimeError(f"SharePoint site lookup returned no site id for {site_url}")
        return data

    async def _list_drives(self, site_id: str) -> list[dict]:
        assert self._client is not None
        drives: list[dict] = []
        url: str | None = f"{GRAPH_BASE_URL}/sites/{quote(site_id, safe='')}/drives"
        while url:
            response = await self._client.get(url)
            if response.status_code >= 400:
                raise RuntimeError(graph_error_message(response, scrub=self._tokens.scrub))
            data = response.json()
            page = data.get("value", []) if isinstance(data, dict) else []
            for drive in page:
                if not isinstance(drive, dict) or not drive.get("id"):
                    continue
                drive_type = drive.get("driveType")
                if drive_type and drive_type != "documentLibrary":
                    continue
                if self._cfg.library_names and drive.get("name") not in self._cfg.library_names:
                    continue
                drives.append(drive)
            url = data.get("@odata.nextLink") if isinstance(data, dict) else None
        return drives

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
                    f"SharePoint delta resync required and full resync failed: {error.get('message', '')}"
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

    def _matches_folder(self, item: dict) -> bool:
        folder_path = self._cfg.folder_path
        if not folder_path:
            return True
        parent = str((item.get("parentReference") or {}).get("path") or "")
        if "root:" in parent:
            relative = parent.split("root:", 1)[1].strip("/")
            return relative == folder_path or relative.startswith(folder_path + "/")
        trimmed = parent.rstrip("/")
        return trimmed.endswith(("/" + folder_path, folder_path))

    # ── Connector protocol ─────────────────────────────────────────────────

    async def discover(self) -> list[DiscoveredRecord]:
        self._ensure_authenticated()
        records: list[DiscoveredRecord] = []
        new_cursors: dict[str, str] = {}

        for site_url in self._cfg.site_urls:
            site = await self._resolve_site(site_url)
            site_id = str(site["id"])
            drives = await self._list_drives(site_id)
            for drive in drives:
                if len(records) >= self._cfg.max_records:
                    break
                drive_id = str(drive["id"])
                initial_url = self._initial_delta_url(drive_id)
                saved_url = self._cursors.get(drive_id)
                remaining = self._cfg.max_records - len(records)
                try:
                    items, delta_link, completed = await self._fetch_delta_pages(
                        saved_url or initial_url,
                        allow_resync=bool(saved_url),
                        max_items=remaining,
                    )
                except _ResyncRequired:
                    logger.warning(
                        "SharePoint delta resync required for drive %s; starting full sync",
                        drive_id,
                    )
                    self._cursors.pop(drive_id, None)
                    items, delta_link, completed = await self._fetch_delta_pages(
                        initial_url,
                        allow_resync=False,
                        max_items=remaining,
                    )

                if delta_link and completed:
                    new_cursors[drive_id] = delta_link
                elif drive_id in self._cursors:
                    new_cursors[drive_id] = self._cursors[drive_id]

                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if "deleted" in item or "@removed" in item:
                        logger.debug("SharePoint: skipping deleted item %s", item.get("id"))
                        continue
                    if "folder" in item or "root" in item:
                        continue
                    if not self._matches_folder(item):
                        continue
                    item_id = item.get("id")
                    if not item_id:
                        continue
                    name = str(item.get("name") or "untitled")
                    source_path = (
                        f"sharepoint://{quote(drive_id, safe='')}/"
                        f"{quote(str(item_id), safe='')}/{quote(name, safe='')}"
                    )
                    records.append(
                        DiscoveredRecord(
                            source_path=source_path,
                            filename=name,
                            file_type=_file_type(name),
                            file_size=int(item.get("size") or 0),
                            last_modified=_parse_datetime(item.get("lastModifiedDateTime")),
                            metadata={
                                "site_id": site_id,
                                "site_url": site_url,
                                "drive_id": drive_id,
                                "drive_name": drive.get("name"),
                                "item_id": str(item_id),
                                "web_url": item.get("webUrl"),
                                "e_tag": item.get("eTag"),
                            },
                        )
                    )

        self._cursors = new_cursors
        self.delta_link = json.dumps({"v": 1, "drives": self._cursors}, sort_keys=True)
        logger.info("SharePoint discover: %d file(s) found", len(records))
        return records

    async def fetch(self, source_path: str) -> FetchedDocument:
        self._ensure_authenticated()
        assert self._client is not None
        if not source_path.startswith("sharepoint://"):
            raise ValueError(f"Invalid SharePoint source path: {source_path}")
        parts = source_path[len("sharepoint://") :].split("/", 2)
        if len(parts) < 2:
            raise ValueError(f"Invalid SharePoint source path: {source_path}")
        drive_id = unquote(parts[0])
        item_id = unquote(parts[1])
        filename = unquote(parts[2]) if len(parts) > 2 and parts[2] else f"{item_id}.bin"

        url = (
            f"{GRAPH_BASE_URL}/drives/{quote(drive_id, safe='')}"
            f"/items/{quote(item_id, safe='')}/content"
        )
        response = await self._client.get(url)
        if response.status_code == 404:
            raise FileNotFoundError(f"SharePoint item not found: {source_path}")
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
            file_type=_file_type(filename),
            content=content,
            file_size=len(content),
            metadata={
                "drive_id": drive_id,
                "item_id": item_id,
                "site_id": None,
                "source": "sharepoint",
            },
        )

    async def health_check(self) -> HealthCheckResult:
        self._ensure_authenticated()
        assert self._client is not None
        start = time.monotonic()
        try:
            url = self._site_graph_url(self._cfg.site_urls[0])
            response = await self._client.get(url, bypass_retry=True)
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
