import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

# Entra tenant IDs are GUIDs or verified domain names (e.g. contoso.onmicrosoft.com).
_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")


def validate_tenant_id(value: str) -> str:
    if not _TENANT_ID_RE.match(value):
        raise ValueError("tenant_id must be a Microsoft Entra tenant ID (GUID) or tenant domain")
    return value


class SharePointConfig(BaseModel):
    connector_type: Literal["sharepoint"] = "sharepoint"

    # App-only Microsoft Graph credentials
    tenant_id: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    client_secret: str = Field(min_length=1)  # credential — omit from GET responses

    # Sites to read (e.g. https://contoso.sharepoint.com/sites/records)
    site_urls: list[str] = Field(min_length=1)
    library_names: list[str] | None = None  # None = every document library
    folder_path: str | None = None  # optional folder filter, relative to drive root

    max_records: int = Field(default=10_000, ge=1)
    max_response_bytes: int = Field(default=52_428_800, ge=1)  # 50MB

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, v: str) -> str:
        return validate_tenant_id(v)

    @field_validator("site_urls")
    @classmethod
    def _validate_site_urls(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for url in v:
            parsed = urlsplit(url.strip())
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                raise ValueError(
                    f"site_urls entries must be HTTPS SharePoint site URLs, got {url!r}"
                )
            cleaned.append(url.strip().rstrip("/"))
        return cleaned

    @field_validator("folder_path")
    @classmethod
    def _normalize_folder_path(cls, v: str | None) -> str | None:
        if v is None:
            return None
        normalized = v.strip().strip("/")
        return normalized or None
