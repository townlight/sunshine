"""Tests for the Massachusetts G.L. c. 4, § 7(26) exemption rule set."""

import re
import uuid
from pathlib import Path

from townlight_core.exemptions import Rule, evaluate, scan_text_with_keywords

from scripts.seed_rules import MASSACHUSETTS_RULES

# The fetched statute text (Dec 16 2026) has clauses (a)-(j) and (l)-(x).
# It states "[ There is no subclause (k).]"; (l) is test/examination materials.
CLAUSES = set("abcdefghij") | set("lmnopqrstuvwx")
CLAUSE_CITE = re.compile(r"\(G\.L\. c\. 4, § 7\(26\)\(([a-z])\)\)")

OLD_CATEGORIES = {
    "MA PRL - Law Enforcement",
    "MA PRL - Personnel Records",
    "MA PRL - Attorney-Client",
}

POSITIVE_SAMPLES = {
    "MA PRL - Law Enforcement": (
        "The police department withheld its investigatory material pending the investigation."
    ),
    "MA PRL - Personnel Records": (
        "The employee's personnel file contains a performance review and medical information."
    ),
    "MA PRL - Attorney-Client": (
        "Counsel marked the legal opinion as attorney-client privileged work product."
    ),
    "MA PRL - Statutory Exemptions (26(a))": (
        "The town clerk denied the request for a CORI report and tax return information."
    ),
    "MA PRL - Internal Personnel Rules (26(b))": (
        "The department's internal personnel rules govern staff scheduling procedures."
    ),
    "MA PRL - Deliberative Process (26(d))": (
        "The draft policy is an inter-agency memorandum about a policy position."
    ),
    "MA PRL - Personal Notebooks (26(e))": (
        "Her personal notebook was not maintained as part of the files."
    ),
    "MA PRL - Voluntary Confidential Commercial Information (26(g))": (
        "The company submitted commercial or financial information under a promise of confidentiality."
    ),
    "MA PRL - Bids and Proposals (26(h))": (
        "The sealed bid was opened at the bid opening and the bid evaluation is underway."
    ),
    "MA PRL - Real Property Appraisals (26(i))": (
        "The appraisal report gives the appraised value of the parcel."
    ),
    "MA PRL - Firearms License Records (26(j))": (
        "The clerk keeps firearms license applications and FID card records."
    ),
    "MA PRL - Test and Examination Materials (26(l))": (
        "The answer key and scoring sheet are used for a standardized test."
    ),
    "MA PRL - Health Care Contracts (26(m))": (
        "The hospital contract is a health care services contract with an HMO contract attached."
    ),
    "MA PRL - Security and Safety Records (26(n))": (
        "The school security plan includes blueprints and a vulnerability assessment."
    ),
    "MA PRL - Employee Personal Contact Information (26(o))": (
        "The employee's home address and personal email are redacted."
    ),
    "MA PRL - Employee Family Member Information (26(p))": (
        "The form lists an employee family member and a family member home address."
    ),
    "MA PRL - Adoption Contact Registry (26(q))": (
        "The adoption contact registry includes adoption contact information."
    ),
    "MA PRL - Child Advocate Records (26(r))": (
        "Records held by the office of the child advocate include a child advocate report."
    ),
    "MA PRL - Energy Supplier Proprietary Information (26(s))": (
        "The municipal aggregator filed its energy supply contract and wholesale energy pricing."
    ),
    "MA PRL - Pension Statements (26(t))": (
        "The pension statement is a statement filed under section 20C of chapter 32."
    ),
    "MA PRL - University of Massachusetts Proprietary Information (26(u))": (
        "The University of Massachusetts withheld its UMass proprietary research data."
    ),
    "MA PRL - Health Policy Commission Records (26(v))": (
        "The health policy commission received HPC cost report data under chapter 6D."
    ),
    "MA PRL - Chapter 90K Personal Information (26(w))": (
        "The file contains a 90K photograph collected under chapter 90K."
    ),
    "MA PRL - Reproductive and Gender-Affirming Care Provider Information (26(x))": (
        "The clinic is a reproductive health care provider offering gender-affirming health care."
    ),
}

ORDINARY_MEETING_MINUTES = (
    "Town Select Board meeting minutes. The board approved the agenda, reviewed the "
    "highway department budget, and scheduled a public hearing on a zoning bylaw "
    "amendment. Motion passed unanimously."
)


def _rules_as_core():
    return [
        Rule(
            id=uuid.uuid4(),
            state_code="MA",
            category=rule["category"],
            rule_type=rule["rule_type"],
            definition=rule["definition"],
            version=1,
        )
        for rule in MASSACHUSETTS_RULES
    ]


def test_every_statute_clause_is_covered_by_a_rule_description():
    cited = set()
    for rule in MASSACHUSETTS_RULES:
        for letter in CLAUSE_CITE.findall(rule["description"]):
            cited.add(letter)
    assert cited == CLAUSES
    assert "k" not in cited  # the fetched statute says there is no subclause (k)


def test_old_three_categories_are_preserved():
    categories = {rule["category"] for rule in MASSACHUSETTS_RULES}
    assert OLD_CATEGORIES <= categories


def test_old_rule_descriptions_cite_the_correct_authority():
    by_category = {rule["category"]: rule for rule in MASSACHUSETTS_RULES}
    assert "(G.L. c. 4, § 7(26)(f))" in by_category["MA PRL - Law Enforcement"]["description"]
    assert "(G.L. c. 4, § 7(26)(c))" in by_category["MA PRL - Personnel Records"]["description"]
    attorney = by_category["MA PRL - Attorney-Client"]["description"]
    assert "Suffolk Construction" in attorney
    assert "not a clause" in attorney
    assert "(26(" not in attorney


def test_categories_are_unique_and_keyword_rules():
    categories = [rule["category"] for rule in MASSACHUSETTS_RULES]
    assert len(categories) == len(set(categories))
    assert all(rule["rule_type"] == "keyword" for rule in MASSACHUSETTS_RULES)
    assert all(len(category) <= 100 for category in categories)


def test_definitions_are_nonempty_with_specific_keywords():
    for rule in MASSACHUSETTS_RULES:
        keywords = [word.strip() for word in rule["definition"].split(",")]
        assert rule["definition"].strip()
        assert all(len(word) >= 2 for word in keywords), rule["category"]
        assert all(word for word in keywords), rule["category"]
        assert rule["description"].strip()


def test_every_keyword_can_match_in_the_shared_scanner():
    for rule in MASSACHUSETTS_RULES:
        for keyword in (word.strip() for word in rule["definition"].split(",")):
            matches = scan_text_with_keywords(f"prefix {keyword} suffix", rule["definition"])
            assert matches, f"{rule['category']}: keyword {keyword!r} did not match"


def test_positive_samples_are_flagged_by_the_shared_evaluator():
    rule_list = _rules_as_core()
    assert set(POSITIVE_SAMPLES) == {rule["category"] for rule in MASSACHUSETTS_RULES}
    for category, sample in POSITIVE_SAMPLES.items():
        flags = evaluate(sample, "MA", rules=rule_list)
        flagged = {flag.category for flag in flags}
        assert category in flagged, f"{category} not flagged for sample: {sample}"


def test_ordinary_meeting_minutes_match_no_ma_rule():
    rule_list = _rules_as_core()
    flags = evaluate(ORDINARY_MEETING_MINUTES, "MA", rules=rule_list)
    assert not [flag for flag in flags if flag.category in POSITIVE_SAMPLES]
    for rule in MASSACHUSETTS_RULES:
        assert not scan_text_with_keywords(ORDINARY_MEETING_MINUTES, rule["definition"]), rule[
            "category"
        ]


class _FakeResult:
    def __init__(self, found: bool):
        self._found = found

    def scalar_one_or_none(self):
        return object() if self._found else None


class _FakeSession:
    def __init__(self, existing_categories: set[str]):
        self._existing = existing_categories
        self.added = []

    async def execute(self, statement):
        params = statement.compile().params
        return _FakeResult(params["category_1"] in self._existing)

    def add(self, obj):
        self.added.append(obj)


async def test_seed_state_adds_new_ma_rules_next_to_existing_old_three():
    from scripts.seed_rules import seed_state

    class _User:
        id = uuid.uuid4()

    session = _FakeSession(OLD_CATEGORIES)
    created, skipped = await seed_state(
        session, _User(), "MA", MASSACHUSETTS_RULES, "MA PRL", "Massachusetts"
    )
    assert skipped == len(OLD_CATEGORIES)
    assert created == len(MASSACHUSETTS_RULES) - len(OLD_CATEGORIES)
    added_categories = {rule.category for rule in session.added}
    assert added_categories == {rule["category"] for rule in MASSACHUSETTS_RULES} - OLD_CATEGORIES


def test_massachusetts_doc_has_table_and_required_warning():
    doc = Path(__file__).resolve().parents[2] / "docs" / "exemptions" / "massachusetts.md"
    text = doc.read_text(encoding="utf-8")
    assert "not legal advice" in text.lower()
    assert "human review" in text.lower()
    for letter in sorted(CLAUSES):
        assert f"| ({letter}) |" in text, f"missing clause {letter} in doc table"
    assert "| (k) |" not in text
    assert "no subclause (k)" in text.lower()
