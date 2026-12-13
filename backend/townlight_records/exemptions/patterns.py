"""Compatibility imports for the shared Core PII detector."""
from townlight_core.exemptions.patterns import (
    BANK_ACCOUNT_PATTERN as BANK_ACCOUNT_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    BANK_ROUTING_PATTERN as BANK_ROUTING_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    CREDIT_CARD_PATTERN as CREDIT_CARD_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    DRIVERS_LICENSE_PATTERNS as DRIVERS_LICENSE_PATTERNS,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    EMAIL_PATTERN as EMAIL_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    PHONE_PATTERN as PHONE_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    SSN_PATTERN as SSN_PATTERN,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    UNIVERSAL_PATTERNS as UNIVERSAL_PATTERNS,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    PIIMatch as PIIMatch,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    PIIPattern as PIIPattern,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    _luhn_check as _luhn_check,  # noqa: PLC0414 - explicit re-export for type checkers
)
from townlight_core.exemptions.patterns import (
    scan_text as scan_text,  # noqa: PLC0414 - explicit re-export for type checkers
)
