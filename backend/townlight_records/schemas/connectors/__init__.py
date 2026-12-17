from typing import Annotated

from pydantic import Field

from townlight_records.schemas.connectors.m365_mail import M365MailConfig
from townlight_records.schemas.connectors.odbc import ODBCConfig
from townlight_records.schemas.connectors.rest_api import RestApiConfig
from townlight_records.schemas.connectors.sharepoint import SharePointConfig

ConnectorConfig = Annotated[
    RestApiConfig | ODBCConfig | SharePointConfig | M365MailConfig,
    Field(discriminator="connector_type"),
]

__all__ = [
    "ConnectorConfig",
    "M365MailConfig",
    "ODBCConfig",
    "RestApiConfig",
    "SharePointConfig",
]
