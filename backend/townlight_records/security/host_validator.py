"""Compatibility re-export for shared connector-host validation primitives."""

from townlight_core.security import (
    BLOCK_REASON as _BLOCK_REASON,
)
from townlight_core.security import (
    BLOCKED_HOSTNAMES as _BLOCKED_HOSTNAMES,
)
from townlight_core.security import (
    BLOCKED_NETWORKS as _BLOCKED_NETWORKS,
)
from townlight_core.security import (
    ODBC_HOST_KEYS as _ODBC_HOST_KEYS,
)
from townlight_core.security import (
    extract_odbc_host,
    is_blocked_host,
    validate_odbc_connection_string,
    validate_url_host,
)
from townlight_core.security import (
    normalize_allowlist as _normalize_allowlist,
)

__all__ = [
    "_BLOCKED_HOSTNAMES",
    "_BLOCKED_NETWORKS",
    "_BLOCK_REASON",
    "_ODBC_HOST_KEYS",
    "_normalize_allowlist",
    "extract_odbc_host",
    "is_blocked_host",
    "validate_odbc_connection_string",
    "validate_url_host",
]
