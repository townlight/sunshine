import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
_MAILBOX_RE = re.compile(r"^[^@\s]+@[^@\s]+$")


class M365MailConfig(BaseModel):
    connector_type: Literal["m365_mail"] = "m365_mail"

    # App-only Microsoft Graph credentials
    tenant_id: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    client_secret: str = Field(min_length=1)  # credential — omit from GET responses

    # Mailboxes to read (UPM/synthetic addresses work too)
    mailbox_addresses: list[str] = Field(min_length=1)
    folder: str = "Inbox"
    include_attachments: bool = True

    max_messages: int = Field(default=10_000, ge=1)
    max_response_bytes: int = Field(default=52_428_800, ge=1)  # 50MB

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, v: str) -> str:
        if not _TENANT_ID_RE.match(v):
            raise ValueError(
                "tenant_id must be a Microsoft Entra tenant ID (GUID) or tenant domain"
            )
        return v

    @field_validator("mailbox_addresses")
    @classmethod
    def _validate_mailboxes(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for address in v:
            stripped = address.strip()
            if not _MAILBOX_RE.match(stripped):
                raise ValueError(f"mailbox_addresses entry is not an email address: {address!r}")
            cleaned.append(stripped)
        return cleaned

    @field_validator("folder")
    @classmethod
    def _validate_folder(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("folder must not be empty")
        return stripped
