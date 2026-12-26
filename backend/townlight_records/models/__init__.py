# Phase 2 Step 5c: ModelRegistry now lives in townlight_core.llm.registry.
# Re-export here so existing imports (`from townlight_records.models import ModelRegistry`)
# keep working.
from townlight_core.llm.registry import ModelRegistry

# Phase 2 Step 5c: PromptTemplate now lives in townlight_core.llm.templates.
# Re-export here so existing imports (`from townlight_records.models import PromptTemplate`)
# keep working.
from townlight_core.llm.templates import PromptTemplate

from townlight_records.models.audit import AuditLog
from townlight_records.models.city_profile import CityProfile
from townlight_records.models.connectors import ConnectorTemplate, SystemCatalog

# Phase 2 models
from townlight_records.models.departments import Department
from townlight_records.models.document import (
    DataSource,
    Document,
    DocumentChunk,
    IngestionStatus,
    SourceType,
)
from townlight_records.models.exemption import (
    DisclosureTemplate,
    ExemptionFlag,
    ExemptionRule,
    FlagStatus,
    RuleType,
)
from townlight_records.models.fees import FeeLineItem, FeeSchedule, FeeWaiver
from townlight_records.models.notifications import NotificationLog, NotificationTemplate
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestEvidenceNote, RequestExemptionDecision
from townlight_records.models.records_files import (
    ReleaseCopyReuse,
    RequestFileEvidence,
    RequestReleaseCopy,
)
from townlight_records.models.request import (
    DocumentCache,
    InclusionStatus,
    RecordsRequest,
    RequestDocument,
    RequestStatus,
)
from townlight_records.models.request_answers import (
    RequestAnswerText,
    RequestLetter,
    RequestPileAnswer,
)
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMailSeen,
    RequestMark,
    RequestPile,
    RequestPileAI,
    RequestPileAIAnswer,
    RequestPileMember,
    RequestPileSettings,
)
from townlight_records.models.request_website import (
    RequestWebAccess,
    RequestWebClosedLink,
    RequestWebReceipt,
    RequestWebRelease,
)
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestPublicStatus,
    RequestTimeline,
    ResponseLetter,
)
from townlight_records.models.search import SearchQuery, SearchResult, SearchSession
from townlight_records.models.service_account import ServiceAccount

# P7 models
from townlight_records.models.sync_failure import SyncFailure, SyncRunLog
from townlight_records.models.user import Base, User, UserRole

__all__ = [
    "AuditLog",
    "Base",
    "CityProfile",
    "ConnectorTemplate",
    "DataSource",
    # Phase 2
    "Department",
    "DisclosureTemplate",
    "Document",
    "DocumentCache",
    "DocumentChunk",
    "ExemptionFlag",
    "ExemptionRule",
    "FeeLineItem",
    "FeeSchedule",
    "FeeWaiver",
    "FlagStatus",
    "InclusionStatus",
    "IngestionStatus",
    "ModelRegistry",
    "NotificationLog",
    "NotificationTemplate",
    "PromptTemplate",
    "RecordsRequest",
    "ReleaseCopyReuse",
    "RequestAnswerText",
    "RequestArtifact",
    "RequestDocument",
    "RequestEvidenceNote",
    "RequestExemptionDecision",
    "RequestFileEvidence",
    "RequestImport",
    "RequestImportRow",
    "RequestLetter",
    "RequestMailSeen",
    "RequestMark",
    "RequestMessage",
    "RequestPile",
    "RequestPileAI",
    "RequestPileAIAnswer",
    "RequestPileAnswer",
    "RequestPileMember",
    "RequestPileSettings",
    "RequestPublicStatus",
    "RequestPublication",
    "RequestReleaseCopy",
    "RequestStatus",
    "RequestTimeline",
    "RequestWebAccess",
    "RequestWebClosedLink",
    "RequestWebReceipt",
    "RequestWebRelease",
    "ResponseLetter",
    "RuleType",
    "SearchQuery",
    "SearchResult",
    "SearchSession",
    "ServiceAccount",
    "SourceType",
    # P7
    "SyncFailure",
    "SyncRunLog",
    "SystemCatalog",
    "User",
    "UserRole",
]
