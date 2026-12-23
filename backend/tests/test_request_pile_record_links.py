"""The service finds repeats through the town's own records, and only through open ones."""
from __future__ import annotations

import uuid

import pytest

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_pile_service import PREFIX, _csv, _file, _settings_body
from townlight_records.models.departments import Department
from townlight_records.models.document import DataSource, Document, DocumentChunk, SourceType

CARD = "Building permit card. Parcel MB-0204. Site address: 14 Merrowby Lane."


async def _add_record(actor_id, name: str, text: str, department: bool = False) -> None:
    async with session_factory() as session:
        source = DataSource(name=f"Source {uuid.uuid4().hex[:8]}", connection_config={},
                            source_type=SourceType.MANUAL_DROP, created_by=actor_id)
        session.add(source)
        department_id = None
        if department:
            owner = Department(name=f"Dept {uuid.uuid4().hex[:6]}", code=uuid.uuid4().hex[:6])
            session.add(owner)
            await session.flush()
            department_id = owner.id
        await session.flush()
        record = Document(source_id=source.id, source_path=f"/records/{name}", filename=name,
                          file_type="txt", file_hash=uuid.uuid4().hex, file_size=len(text),
                          department_id=department_id)
        session.add(record)
        await session.flush()
        session.add(DocumentChunk(document_id=record.id, chunk_index=0, content_text=text,
                                  token_count=len(text.split())))
        await session.commit()


async def _same_piles(api, headers, *texts: str) -> list[dict]:
    """Add the requests and give back every same-request pile that they are in."""
    rows = [["2027-08-23", f"Person {index}", f"p{index}@example.org", text]
            for index, text in enumerate(texts)]
    preview = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file(f"{uuid.uuid4().hex}.csv", _csv(rows))]},
        headers=headers)).json()
    added = await api.post(f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []},
                           headers=headers)
    assert added.status_code == 200, added.text
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    found = {pile["id"]: pile for item in listing["items"] for pile in item["piles"]}
    return [pile for pile in found.values() if pile["relation"] == "same_request"]


ASKS = ("Please send the building permits for parcel MB-0204 for 2024.",
        "Please send the building permits for 14 Merrowby Lane for 2024.")


@pytest.mark.asyncio
@pytest.mark.parametrize("owned", [False, True])
async def test_a_record_joins_a_code_and_an_address_unless_one_department_owns_it(
        native_api, owned):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"),
                          headers=headers)).status_code == 200
    await _add_record(actor_id, "permit-118.txt", CARD, department=owned)
    same = await _same_piles(api, headers, *ASKS)
    if owned:
        assert same == []
        return
    assert len(same) == 1
    detail = (await api.get(f"{PREFIX}/piles/{same[0]['id']}", headers=headers)).json()
    assert detail["state"] == "suggested"
    assert len(detail["members"]) == 2
    assert 'The town record "permit-118.txt" gives 14 Merrowby Lane for MB-0204.' in str(detail)


@pytest.mark.asyncio
async def test_a_second_case_at_a_double_house_number_stops_the_link(native_api):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"),
                          headers=headers)).status_code == 200
    await _add_record(actor_id, "a.txt", "Incident INC-2025-0061 at 14 Merrowby Lane.")
    await _add_record(actor_id, "b.txt", "Incident INC-2025-0077 at 12-14 Merrowby Lane.")
    assert await _same_piles(
        api, headers, "Please send the police report for INC-2025-0061 for July 2025.",
        "Please send the police report for 14 Merrowby Lane for July 2025.") == []
