from typing import Annotated

from pydantic import Field

from townlight_records.schemas.connectors.odbc import ODBCConfig
from townlight_records.schemas.connectors.rest_api import RestApiConfig

ConnectorConfig = Annotated[
    RestApiConfig | ODBCConfig,
    Field(discriminator="connector_type"),
]

__all__ = ["ConnectorConfig", "ODBCConfig", "RestApiConfig"]
