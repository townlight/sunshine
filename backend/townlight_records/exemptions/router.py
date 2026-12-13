import re
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from townlight_core.exemptions import RuleEvaluationError

from townlight_records.audit.logger import write_audit_log
from townlight_records.auth.dependencies import (
    has_department_access,
    require_department_or_404,
    require_role,
)
from townlight_records.database import get_async_session
from townlight_records.exemptions.engine import scan_request_documents
from townlight_records.models.city_profile import CityProfile
from townlight_records.models.exemption import (
    DisclosureTemplate,
    ExemptionFlag,
    ExemptionRule,
    FlagStatus,
    RuleType,
)
from townlight_records.models.request import RecordsRequest
from townlight_records.models.user import User, UserRole
from townlight_records.schemas.exemption import (
    DisclosureTemplateCreate,
    DisclosureTemplateRead,
    DisclosureTemplateRendered,
    DisclosureTemplateUpdate,
    ExemptionAccuracyReport,
    ExemptionDashboard,
    ExemptionFlagRead,
    ExemptionFlagReview,
    ExemptionRuleCreate,
    ExemptionRuleRead,
    ExemptionRuleUpdate,
)

router = APIRouter(prefix="/exemptions", tags=["exemptions"])


# --- Rules CRUD ---

@router.post("/rules/", response_model=ExemptionRuleRead, status_code=201)
async def create_rule(
    data: ExemptionRuleCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    rule = ExemptionRule(
        state_code=data.state_code,
        category=data.category,
        rule_type=data.rule_type,
        rule_definition=data.rule_definition,
        description=data.description,
        enabled=data.enabled,
        created_by=user.id,
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)

    await write_audit_log(
        session=session, action="create_exemption_rule", resource_type="exemption_rule",
        resource_id=str(rule.id), user_id=user.id,
        details={"state": data.state_code, "category": data.category, "type": data.rule_type.value},
    )
    return rule


@router.get("/rules/", response_model=list[ExemptionRuleRead])
async def list_rules(
    state_code: str | None = None,
    enabled: bool | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    stmt = select(ExemptionRule).order_by(ExemptionRule.state_code, ExemptionRule.category)
    if state_code:
        stmt = stmt.where(ExemptionRule.state_code == state_code)
    if enabled is not None:
        stmt = stmt.where(ExemptionRule.enabled == enabled)
    result = await session.execute(stmt)
    return result.scalars().all()


@router.patch("/rules/{rule_id}", response_model=ExemptionRuleRead)
async def update_rule(
    rule_id: uuid.UUID,
    data: ExemptionRuleUpdate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    rule = await session.get(ExemptionRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    if data.rule_definition is not None:
        rule.rule_definition = data.rule_definition
    if data.description is not None:
        rule.description = data.description
    if data.enabled is not None:
        rule.enabled = data.enabled
    rule.version += 1

    await session.commit()
    await session.refresh(rule)

    await write_audit_log(
        session=session, action="update_exemption_rule", resource_type="exemption_rule",
        resource_id=str(rule.id), user_id=user.id,
        details=data.model_dump(exclude_none=True),
    )
    return rule


# --- Rule history & testing ---

@router.get("/rules/{rule_id}/history")
async def get_rule_history(
    rule_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Get audit history for an exemption rule."""
    from townlight_records.models.audit import AuditLog

    rule = await session.get(ExemptionRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    result = await session.execute(
        select(AuditLog)
        .where(
            AuditLog.resource_type == "exemption_rule",
            AuditLog.resource_id == str(rule_id),
        )
        .order_by(AuditLog.timestamp.desc())
        .limit(50)
    )
    logs = result.scalars().all()

    return [
        {
            "id": log.id,
            "action": log.action,
            "timestamp": log.timestamp.isoformat(),
            "user_id": str(log.user_id) if log.user_id else None,
            "details": log.details,
        }
        for log in logs
    ]


class RuleTestRequest(BaseModel):
    sample_text: str


class RuleTestMatch(BaseModel):
    matched_text: str
    start: int
    end: int


class RuleTestResponse(BaseModel):
    rule_id: uuid.UUID
    rule_type: str
    matched: bool
    matches: list[RuleTestMatch]


@router.post("/rules/{rule_id}/test", response_model=RuleTestResponse)
async def test_rule(
    rule_id: uuid.UUID,
    body: RuleTestRequest,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Test a rule against sample text. Returns match results.

    Uses the `regex` library with timeout=2s to prevent ReDoS on
    admin-entered patterns.
    """
    rule = await session.get(ExemptionRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    matches: list[RuleTestMatch] = []

    if rule.rule_type == RuleType.REGEX:
        try:
            import regex
            pattern = regex.compile(rule.rule_definition, regex.IGNORECASE)
            for m in pattern.finditer(body.sample_text, timeout=2):
                matches.append(RuleTestMatch(
                    matched_text=m.group()[:200],
                    start=m.start(),
                    end=m.end(),
                ))
        except regex.error as e:
            raise HTTPException(status_code=422, detail=f"Invalid regex pattern: {e}")
        except TimeoutError:
            raise HTTPException(status_code=408, detail="Regex execution timed out (possible catastrophic backtracking)")

    elif rule.rule_type == RuleType.KEYWORD:
        # Keywords are comma-separated in rule_definition
        keywords = [k.strip().lower() for k in rule.rule_definition.split(",") if k.strip()]
        text_lower = body.sample_text.lower()
        for kw in keywords:
            start = 0
            while True:
                idx = text_lower.find(kw, start)
                if idx == -1:
                    break
                matches.append(RuleTestMatch(
                    matched_text=body.sample_text[idx:idx + len(kw)],
                    start=idx,
                    end=idx + len(kw),
                ))
                start = idx + 1

    elif rule.rule_type == RuleType.LLM_PROMPT:
        raise HTTPException(
            status_code=400,
            detail="LLM-based rules cannot be tested with sample text — they require full document context.",
        )

    return RuleTestResponse(
        rule_id=rule.id,
        rule_type=rule.rule_type.value,
        matched=len(matches) > 0,
        matches=matches,
    )


# --- Scanning ---

@router.post("/scan/{request_id}")
async def scan_for_exemptions(
    request_id: uuid.UUID,
    state_code: str = Query(default="CO", pattern="^[A-Z]{2}$"),
    use_llm: bool = False,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Scan all documents attached to a request for exemptions."""
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    try:
        flags = await scan_request_documents(session, request_id, state_code)
    except RuleEvaluationError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=f"Scan incomplete: {exc}") from exc

    # Optional LLM secondary pass
    llm_flags = []
    if use_llm:
        from townlight_records.exemptions.llm_reviewer import llm_suggest_exemptions
        from townlight_records.models.document import DocumentChunk
        from townlight_records.models.request import RequestDocument

        result = await session.execute(
            select(RequestDocument.document_id).where(RequestDocument.request_id == request_id)
        )
        doc_ids = [r[0] for r in result.fetchall()]
        if doc_ids:
            chunks_result = await session.execute(
                select(DocumentChunk).where(DocumentChunk.document_id.in_(doc_ids))
            )
            for chunk in chunks_result.scalars().all():
                suggestions = await llm_suggest_exemptions(
                    chunk.content_text, chunk.id, request_id, state_code
                )
                for s in suggestions:
                    flag = ExemptionFlag(
                        chunk_id=s["chunk_id"],
                        request_id=s["request_id"],
                        category=s["category"],
                        matched_text=s["matched_text"],
                        confidence=s["confidence"],
                        status=FlagStatus.FLAGGED,
                    )
                    session.add(flag)
                    llm_flags.append(flag)
            await session.commit()

    await write_audit_log(
        session=session, action="scan_exemptions", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={
            "state_code": state_code, "rules_flags": len(flags),
            "llm_flags": len(llm_flags), "use_llm": use_llm,
        },
        ai_generated=use_llm,
    )

    return {
        "request_id": str(request_id),
        "rules_flags_created": len(flags),
        "llm_flags_created": len(llm_flags),
        "total_flags": len(flags) + len(llm_flags),
    }


# --- Flag Review ---

@router.get("/flags/{request_id}", response_model=list[ExemptionFlagRead])
async def list_flags(
    request_id: uuid.UUID,
    status: FlagStatus | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    stmt = select(ExemptionFlag).where(
        ExemptionFlag.request_id == request_id
    ).order_by(ExemptionFlag.confidence.desc())
    if status:
        stmt = stmt.where(ExemptionFlag.status == status)
    result = await session.execute(stmt)
    return result.scalars().all()


@router.patch("/flags/{flag_id}", response_model=ExemptionFlagRead)
async def review_flag(
    flag_id: uuid.UUID,
    data: ExemptionFlagReview,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    # 404-unification: this route has only flag_id in the path, so the flag
    # must load before we can resolve its parent request. To prevent an
    # information-disclosure side channel (404 for missing flag vs 403 for
    # cross-department flag would let an attacker probe flag_id existence),
    # every failure mode returns the same 404 "Flag not found" response.
    # Also fixes a prior orphan-flag fail-open: the old code guarded the
    # dept check behind ``if req:`` and silently skipped it when the parent
    # request was missing.
    flag = await session.get(ExemptionFlag, flag_id)
    req = await session.get(RecordsRequest, flag.request_id) if flag else None
    if not flag or not req or not has_department_access(user, req.department_id):
        raise HTTPException(status_code=404, detail="Flag not found")

    if data.status not in (FlagStatus.ACCEPTED, FlagStatus.REJECTED, FlagStatus.REVIEWED):
        raise HTTPException(status_code=400, detail="Status must be accepted, rejected, or reviewed")

    flag.status = data.status
    flag.reviewed_by = user.id
    flag.reviewed_at = datetime.now(UTC)
    flag.review_reason = data.review_reason

    await session.commit()
    await session.refresh(flag)

    await write_audit_log(
        session=session, action="review_exemption_flag", resource_type="exemption_flag",
        resource_id=str(flag.id), user_id=user.id,
        details={
            "category": flag.category, "decision": data.status.value,
            "reason": data.review_reason, "request_id": str(flag.request_id),
        },
    )
    return flag


# --- Dashboard ---

@router.get("/dashboard/accuracy", response_model=list[ExemptionAccuracyReport])
async def exemption_accuracy(
    department_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    """Acceptance/rejection rates by category, optionally filtered by department."""
    stmt = (
        select(
            ExemptionFlag.category,
            ExemptionFlag.status,
            func.count(ExemptionFlag.id),
        )
        .group_by(ExemptionFlag.category, ExemptionFlag.status)
    )

    if department_id:
        stmt = stmt.join(
            RecordsRequest, ExemptionFlag.request_id == RecordsRequest.id
        ).where(RecordsRequest.department_id == department_id)
    if date_from:
        stmt = stmt.where(ExemptionFlag.created_at >= date_from)
    if date_to:
        stmt = stmt.where(ExemptionFlag.created_at <= date_to)

    result = await session.execute(stmt)
    rows = result.fetchall()

    # Aggregate by category
    cats: dict[str, dict] = {}
    for category, status_val, count in rows:
        if category not in cats:
            cats[category] = {"total": 0, "accepted": 0, "rejected": 0, "pending": 0}
        cats[category]["total"] += count
        if status_val == FlagStatus.ACCEPTED:
            cats[category]["accepted"] += count
        elif status_val == FlagStatus.REJECTED:
            cats[category]["rejected"] += count
        else:
            cats[category]["pending"] += count

    reports = []
    for cat, data in sorted(cats.items()):
        reviewed = data["accepted"] + data["rejected"]
        rate = data["accepted"] / reviewed if reviewed > 0 else 0.0
        reports.append(ExemptionAccuracyReport(
            category=cat,
            total_flags=data["total"],
            accepted=data["accepted"],
            rejected=data["rejected"],
            pending=data["pending"],
            acceptance_rate=round(rate, 3),
        ))
    return reports


@router.get("/dashboard/export")
async def export_flag_data(
    format: str = "json",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    """Export exemption flag data as JSON or CSV."""
    stmt = select(ExemptionFlag).order_by(ExemptionFlag.created_at.desc())
    if date_from:
        stmt = stmt.where(ExemptionFlag.created_at >= date_from)
    if date_to:
        stmt = stmt.where(ExemptionFlag.created_at <= date_to)
    result = await session.execute(stmt)
    flags = result.scalars().all()

    if format == "csv":
        import csv
        import io

        from fastapi.responses import StreamingResponse

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "id", "request_id", "category", "confidence",
            "status", "reviewed_by", "reviewed_at", "created_at",
        ])
        for f in flags:
            writer.writerow([
                str(f.id), str(f.request_id), f.category, f.confidence,
                f.status.value, str(f.reviewed_by) if f.reviewed_by else "",
                str(f.reviewed_at) if f.reviewed_at else "", str(f.created_at),
            ])
        output.seek(0)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=exemption-flags.csv"},
        )

    # Default: JSON
    return [
        {
            "id": str(f.id),
            "request_id": str(f.request_id),
            "category": f.category,
            "confidence": f.confidence,
            "status": f.status.value,
            "reviewed_by": str(f.reviewed_by) if f.reviewed_by else None,
            "reviewed_at": str(f.reviewed_at) if f.reviewed_at else None,
            "created_at": str(f.created_at),
        }
        for f in flags
    ]


@router.get("/dashboard", response_model=ExemptionDashboard)
async def exemption_dashboard(
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    total = (await session.execute(select(func.count(ExemptionFlag.id)))).scalar() or 0

    by_status = {}
    for s in FlagStatus:
        count = (await session.execute(
            select(func.count(ExemptionFlag.id)).where(ExemptionFlag.status == s)
        )).scalar() or 0
        by_status[s.value] = count

    by_category = {}
    cat_result = await session.execute(
        select(ExemptionFlag.category, func.count(ExemptionFlag.id))
        .group_by(ExemptionFlag.category)
    )
    for cat, count in cat_result.fetchall():
        by_category[cat] = count

    reviewed = by_status.get("accepted", 0) + by_status.get("rejected", 0)
    acceptance_rate = by_status.get("accepted", 0) / reviewed if reviewed > 0 else 0.0

    total_rules = (await session.execute(select(func.count(ExemptionRule.id)))).scalar() or 0
    active_rules = (await session.execute(
        select(func.count(ExemptionRule.id)).where(ExemptionRule.enabled.is_(True))
    )).scalar() or 0

    return ExemptionDashboard(
        total_flags=total, by_status=by_status, by_category=by_category,
        acceptance_rate=round(acceptance_rate, 3),
        total_rules=total_rules, active_rules=active_rules,
    )


# --- Templates ---

@router.get("/templates/", response_model=list[DisclosureTemplateRead])
async def list_templates(
    template_type: str | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    stmt = select(DisclosureTemplate).order_by(DisclosureTemplate.template_type)
    if template_type:
        stmt = stmt.where(DisclosureTemplate.template_type == template_type)
    result = await session.execute(stmt)
    return result.scalars().all()


@router.post("/templates/", response_model=DisclosureTemplateRead, status_code=201)
async def create_template(
    data: DisclosureTemplateCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    template = DisclosureTemplate(
        template_type=data.template_type,
        state_code=data.state_code,
        content=data.content,
        updated_by=user.id,
    )
    session.add(template)
    await session.commit()
    await session.refresh(template)

    await write_audit_log(
        session=session, action="create_disclosure_template", resource_type="disclosure_template",
        resource_id=str(template.id), user_id=user.id,
        details={"type": data.template_type, "state": data.state_code},
    )
    return template


@router.get("/templates/{template_id}/render", response_model=DisclosureTemplateRendered)
async def render_template(
    template_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Render a template with city profile variables substituted."""
    template = await session.get(DisclosureTemplate, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    # Load city profile for variable substitution
    result = await session.execute(select(CityProfile).limit(1))
    profile = result.scalar_one_or_none()

    variables = {}
    if profile:
        variables = {
            "CITY_NAME": profile.city_name or "",
            "STATE": profile.state or "",
            "CONTACT_NAME": "",
            "CONTACT_EMAIL": "",
            "CONTACT_TITLE": "",
            "EFFECTIVE_DATE": datetime.now(UTC).strftime("%B %d, %Y"),
            "STATE_STATUTE": "",
            "DISCLOSURE_URL": "",
            "FACILITY_ADDRESS": "",
            "SERVER_OS": "",
            "SERVER_CPU": "",
            "SERVER_RAM": "",
            "SERVER_STORAGE": "",
        }
        # Pull extra fields from profile_data JSONB if available
        if profile.profile_data and isinstance(profile.profile_data, dict):
            for key in variables:
                if key.lower() in profile.profile_data:
                    variables[key] = str(profile.profile_data[key.lower()])

    rendered = template.content
    for key, value in variables.items():
        if value:
            rendered = rendered.replace("{{" + key + "}}", value)

    has_unresolved = bool(re.search(r"\{\{\w+\}\}", rendered))

    return DisclosureTemplateRendered(
        id=template.id,
        template_type=template.template_type,
        rendered_content=rendered,
        has_unresolved_variables=has_unresolved,
    )


@router.put("/templates/{template_id}", response_model=DisclosureTemplateRead)
async def update_template(
    template_id: uuid.UUID,
    data: DisclosureTemplateUpdate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.ADMIN)),
):
    template = await session.get(DisclosureTemplate, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if data.content is not None:
        template.content = data.content
        template.version += 1
    if data.state_code is not None:
        template.state_code = data.state_code
    template.updated_by = user.id
    template.updated_at = datetime.now(UTC)

    await session.commit()
    await session.refresh(template)

    await write_audit_log(
        session=session, action="update_disclosure_template", resource_type="disclosure_template",
        resource_id=str(template.id), user_id=user.id,
        details={"template_type": template.template_type, "new_version": template.version},
    )
    return template
