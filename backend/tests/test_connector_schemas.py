import pytest
from pydantic import ValidationError

from townlight_records.schemas.connectors import ConnectorConfig
from townlight_records.schemas.connectors.m365_mail import M365MailConfig
from townlight_records.schemas.connectors.odbc import ODBCConfig
from townlight_records.schemas.connectors.rest_api import RestApiConfig
from townlight_records.schemas.connectors.sharepoint import SharePointConfig


class TestRestApiConfig:
    def test_defaults(self):
        cfg = RestApiConfig(
            base_url="https://api.example.gov",
            endpoint_path="/records",
            auth_method="none",
        )
        assert cfg.pagination_style == "none"
        assert cfg.max_records == 10_000
        assert cfg.connector_type == "rest_api"

    def test_cursor_pagination_requires_json(self):
        with pytest.raises(
            ValidationError, match="pagination_style='cursor' requires response_format='json'"
        ):
            RestApiConfig(
                base_url="https://api.example.gov",
                endpoint_path="/records",
                auth_method="none",
                pagination_style="cursor",
                response_format="csv",
            )

    def test_cursor_pagination_with_json_is_valid(self):
        cfg = RestApiConfig(
            base_url="https://api.example.gov",
            endpoint_path="/records",
            auth_method="none",
            pagination_style="cursor",
            response_format="json",
        )
        assert cfg.pagination_style == "cursor"


class TestODBCConfig:
    def test_valid_config(self):
        cfg = ODBCConfig(
            connection_string="Server=db.example.gov;Database=test",
            table_name="public_records",
            pk_column="id",
        )
        assert cfg.connector_type == "odbc"
        assert cfg.batch_size == 500

    def test_invalid_table_name_rejects_sql_injection(self):
        with pytest.raises(ValidationError):
            ODBCConfig(
                connection_string="Server=db.example.gov;Database=test",
                table_name="records; DROP TABLE users--",
                pk_column="id",
            )

    def test_invalid_pk_column(self):
        with pytest.raises(ValidationError):
            ODBCConfig(
                connection_string="Server=db.example.gov;Database=test",
                table_name="records",
                pk_column="1invalid",
            )

    def test_modified_column_none_is_valid(self):
        cfg = ODBCConfig(
            connection_string="Server=db.example.gov;Database=test",
            table_name="records",
            pk_column="id",
            modified_column=None,
        )
        assert cfg.modified_column is None


class TestSharePointConfig:
    def _valid(self, **overrides):
        data = {
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "client_id": "22222222-2222-2222-2222-222222222222",
            "client_secret": "synthetic-secret",
            "site_urls": ["https://sampleton.sharepoint.com/sites/records/"],
        }
        data.update(overrides)
        return SharePointConfig(**data)

    def test_valid_config_defaults(self):
        cfg = self._valid()
        assert cfg.connector_type == "sharepoint"
        assert cfg.site_urls == ["https://sampleton.sharepoint.com/sites/records"]
        assert cfg.library_names is None
        assert cfg.folder_path is None

    def test_folder_path_normalized(self):
        cfg = self._valid(folder_path="/Public Records/Permits/")
        assert cfg.folder_path == "Public Records/Permits"

    def test_requires_at_least_one_site_url(self):
        with pytest.raises(ValidationError):
            self._valid(site_urls=[])

    def test_rejects_non_https_site_url(self):
        with pytest.raises(ValidationError, match="HTTPS"):
            self._valid(site_urls=["http://sampleton.sharepoint.com/sites/records"])

    def test_rejects_invalid_tenant_id(self):
        with pytest.raises(ValidationError):
            self._valid(tenant_id="bad tenant/../x")


class TestM365MailConfig:
    def _valid(self, **overrides):
        data = {
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "client_id": "22222222-2222-2222-2222-222222222222",
            "client_secret": "synthetic-secret",
            "mailbox_addresses": ["records@sampleton.example"],
        }
        data.update(overrides)
        return M365MailConfig(**data)

    def test_valid_config_defaults(self):
        cfg = self._valid()
        assert cfg.connector_type == "m365_mail"
        assert cfg.folder == "Inbox"
        assert cfg.include_attachments is True

    def test_requires_at_least_one_mailbox(self):
        with pytest.raises(ValidationError):
            self._valid(mailbox_addresses=[])

    def test_rejects_invalid_mailbox(self):
        with pytest.raises(ValidationError):
            self._valid(mailbox_addresses=["not-an-address"])

    def test_rejects_empty_folder(self):
        with pytest.raises(ValidationError):
            self._valid(folder="   ")


class TestConnectorConfigDiscriminatedUnion:
    def test_parse_rest_api(self):
        from pydantic import TypeAdapter

        adapter = TypeAdapter(ConnectorConfig)
        cfg = adapter.validate_python(
            {
                "connector_type": "rest_api",
                "base_url": "https://api.example.gov",
                "endpoint_path": "/records",
                "auth_method": "none",
            }
        )
        assert isinstance(cfg, RestApiConfig)

    def test_parse_odbc(self):
        from pydantic import TypeAdapter

        adapter = TypeAdapter(ConnectorConfig)
        cfg = adapter.validate_python(
            {
                "connector_type": "odbc",
                "connection_string": "Server=db.example.gov;Database=test",
                "table_name": "records",
                "pk_column": "id",
            }
        )
        assert isinstance(cfg, ODBCConfig)

    def test_parse_sharepoint(self):
        from pydantic import TypeAdapter

        adapter = TypeAdapter(ConnectorConfig)
        cfg = adapter.validate_python(
            {
                "connector_type": "sharepoint",
                "tenant_id": "11111111-1111-1111-1111-111111111111",
                "client_id": "22222222-2222-2222-2222-222222222222",
                "client_secret": "synthetic-secret",
                "site_urls": ["https://sampleton.sharepoint.com/sites/records"],
            }
        )
        assert isinstance(cfg, SharePointConfig)

    def test_parse_m365_mail(self):
        from pydantic import TypeAdapter

        adapter = TypeAdapter(ConnectorConfig)
        cfg = adapter.validate_python(
            {
                "connector_type": "m365_mail",
                "tenant_id": "11111111-1111-1111-1111-111111111111",
                "client_id": "22222222-2222-2222-2222-222222222222",
                "client_secret": "synthetic-secret",
                "mailbox_addresses": ["records@sampleton.example"],
            }
        )
        assert isinstance(cfg, M365MailConfig)
