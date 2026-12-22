# Clerk flood test data (Townlight Records)

This folder is a deterministic generator for made-up municipal records and a
flood of public records requests. It builds two invented towns:

- **big**: City of Vista Verde, Colorado (population 118,400). About 6,000
  documents and 2,400 requests.
- **small**: Town of Quarry Brook, Massachusetts (population 812). About 1,200
  documents dated 1999-2027 and 240 requests, with a quiet start and a later
  surge.

Everything is made up. None of the people, towns, addresses, businesses, phone
numbers, emails, or documents are real. Do not treat any part of the output as
a real municipal record. The watermark `TOWNLIGHT SYNTHETIC TEST DATA — NOT A
REAL MUNICIPAL RECORD` is on every document and request file.

## How to build

Use Python 3.12 with the packages in the project test environment (pytest,
ruff, pdfplumber, python-docx, openpyxl, Pillow, and townlight_core).

```
python tests/clerk_flood/generator.py --profile big --set full --out <dir>
python tests/clerk_flood/generator.py --profile small --set full --out <dir>
python tests/clerk_flood/generator.py --profile big --set ci --out <dir>
python tests/clerk_flood/generator.py --profile small --set ci --out <dir>
```

- `full` builds the full counts. It is never committed. Target size is under
  1.5 GB and under 15 minutes per profile in one process.
- `ci` builds a small committed set under `tests/clerk_flood/fixture_ci/`.
  Each town has at most 60 documents and 80 requests, and both towns together
  are under 6 MB. Every scenario, sensitive category and file type appears at
  least once.
- `--full-manifests <path>` also records the full set's count and the SHA-256
  of its `MANIFEST.sha256` in the given JSON file. The committed summary is
  `FULL-MANIFESTS.json`.

The same command produces the same bytes; this is checked on Windows only. Text
files use LF line endings, docx and xlsx zip entries are stored uncompressed
with fixed timestamps and metadata, dates are fixed, and no model or network
call is made. The docx writer builds a minimal OOXML package directly. Image
files (PNG, JPEG, TIFF) and the image-only PDF use Pillow drawing and fixed
settings; their bytes can depend on the Pillow version (and JPEG/TIFF library
version). The versions used for the recorded manifests are pinned in
`FULL-MANIFESTS.json` (Python, Pillow, openpyxl, python-docx and townlight_core).
`tests/clerk_flood/.gitattributes` keeps Git from changing bytes in the
committed CI sets.

## Quality gates

```
python tests/clerk_flood/check_quality.py <set dir>
```

`check_quality.py` prints one line per gate and exits 1 if any gate fails.
The test file also runs the gates on the built CI sets. The gates check:

1. Repeat-group wording: median pairwise 3-gram similarity, and shared 7-word
   runs after slot values are removed.
2. Near misses: closeness to their closest group member.
3. Dates: no document names a permit, case, project, purchase order or invoice
   that starts after the document's true date (except planted wrong-date
   files).
4. Masked paragraphs (replaces the old clone and length gates): after names,
   places, numbers and dates are replaced and whitespace is collapsed, no
   paragraph over 120 characters appears in more than 5% of the documents of
   its kind (kinds with 30 or more text documents). A short allow list covers
   standard legal clauses in contracts and bids and printed form text.
6. Minimum text length for text documents.
7. Office hours for walk-in and paper receipts, and the share of requests that
   ask about a future period.
8. Group sizes and truth fields (`answers_status`, answer counts and variants).
10. Recomputed groups: requests with the same topic, thing and requested period
    must be in the same group (ordinary, burst, special, police, etc.).
11. Answer truth: every `planted` or `partial` answer with a text layer contains
    the asked thing (or matches the asked kind and period for period-only
    records) and has a true date inside the period; no unlisted document of the
    asked kinds matches the same thing and period (except a `partial` set
    truncated at 50 with a true count).
12. Sensitive scan: SSNs, `.example` work emails, home-address/phone, witness,
    patron and other structured sensitive fields in document text must all be
    listed in `truth/sensitive.jsonl`.
13. Duplicate files share all document flags with their source.
14. Group wording variety: in each group of 5 or more, at least 40% describe
    the thing without its official number and at least 40% give the period
    another way; at least 60% of near misses change the address, person,
    permit, project or record type rather than only the period.
15. No path part comes from a date slash, and request ids are in received-time
    order.
16. Same text means same topic, thing, requested period, answers and group, or
    all copies are unclear.
17. Every clear request holds its `text_clues` word for word in its text, and
    the thing clue points to exactly one thing in the town world.
18. `verbatim_copy_of` equals the earliest request with the same normalized
    text (subject line and greeting block left out, whitespace collapsed, lower
    case) and never points forward.
19. The record kinds named by words in the request text (small keyword table in
    the gate, written apart from the wording files) must appear in the answer
    list when the town holds a matching document in the period; `same_request`
    groups have one answer list.

The generator refuses to delete a non-empty `--out` folder unless it contains
the `.clerk-flood-set` marker written by this tool.

## What the output contains

```
<out>/
  documents/<department>/<file>     records in pdf, docx, xlsx, csv, txt,
                                    html, eml, json, png, jpg, tiff
  requests/backlog.csv              oldest requests on a clerk's messy list
  requests/<date>/<seq>-<form>.*    individual requests as .eml, .json,
                                    .png (scanned letter) or .txt (walk-in note)
  truth/documents.jsonl             one row per document file
  truth/sensitive.jsonl             one row per planted sensitive or look-alike text
  truth/requests.jsonl              one row per request
  truth/groups.jsonl                repeat-request groups and member ids
  truth/world.json                  the shared small world (town, staff, parcels,
                                    businesses, projects, permits, cases, meetings,
                                    senders)
  truth/rules.json                  state records rules with citations
  MANIFEST.sha256                   SHA-256 of every file in the set
```

### Truth files

Truth files hold only what was planted, never computed product answers (no
due dates, fees, exemption decisions or release decisions).

- `documents.jsonl`: id, path, kind, department, true date, sha256, duplicate
  link, version link, world references, file type, layout number, and planted
  flags (scanned, image-only, malformed, empty, prompt injection, date issue,
  long).
- `sensitive.jsonl`: document id, file, category, exact text, and whether the
  text is sensitive (`true`) or a non-sensitive look-alike (`false`). Values
  are written where the layout places them by one helper (`sensitive.py`) and
  recorded at the same time. Sensitive kinds and fields: personal data (SSN on
  a W-9 in a vendor/permit file, bank account on payroll or ACH forms, home
  phone or address on complaint and application sheets, and a home phone read
  into minutes by mistake); medical notes in leave requests, police/fire run
  sheets, housing and health files; minors in police, library, housing,
  enforcement, aging and animal-control files; victim and witness contacts;
  open-investigation notes; privileged attorney-client advice in legal memos,
  closed-session minutes and emails; personnel evaluations; job-applicant SSN
  and salary/reference checks; trade-secret bid pricing; utility customer
  account data; library patron/card records; security alarm codes, key control
  and badge plans. Look-alikes are marked `sensitive: false`: business phone
  numbers, public officials' work emails at `*.example`, and old permit or
  license numbers shaped like an SSN.
- `requests.jsonl`: id, intake file or backlog row, received time with offset,
  sender id, origin (`person`, `person_with_ai`, `script`), scenario, group id,
  near-miss link, legal path, departments, answer status (`planted`, `partial`,
  `not_held`, `none_exist`, `needs_clarification`, `not_a_request`), planted
  answer document ids and true count, answer document variants, requested
  period (`null` when the text names no period, so there is no period limit),
  structured `thing`, canonical `period_label`, per-template `asks` kinds and
  `all_records` flag, per-item `answer_queries`, `text_clues` (`{"thing": "...",
  "period": "..."}` exact phrases copied from the request text) and
  `verbatim_copy_of` (earliest request with the same normalized text), clear
  flag, and planted flags such as after 3 pm, weekend, holiday, office closed
  and the repeated DST hour. Answers come from the request template: documents
  of the asked kinds about the thing in the period the text gives; a thing asked
  for in `asks_missing` makes the status `partial`, or `not_held` when nothing
  is left. `asked_kinds_only_outside_period` lists asked kinds that the town
  holds for that thing, but only with dates outside the asked period.
- Request wording in `wording/agenda_bank.json` supplies 120 agenda items with
  their own facts, debate and vote for minutes, packets and agendas.
- `groups.jsonl`: group id, topic, description, ordered member ids and
  `relation` (`same_request` when all members have one answer list, else
  `same_matter`).
- `world.json`: every world entity has a start date, and most have an end date.
  Meetings have start and end times. Project stages and case timelines give
  documents a shared story.
- `rules.json`: plain state rules copied from the project brief, each with its
  citation and `"checked": "2026-12-22"`.

### Request wording

Hand-written request wording lives in `wording/`:

- `big_requests.json`, `small_requests.json`: at least 14 complete request
  texts for each topic, written as different people, with varied subjects.
  Each template declares `asks` (record kinds it asks for), `asks_missing`
  (things this town does not hold), `project_type` (which project type it fits;
  water-main wording is used only for the water-main project), `names_period`
  and `all_records`. Slots are limited to the reference value, address forms
  and date range.
- `broad.json`: broad AI-style requests with ten list styles and lengths.
- `special.json`: hand-written short scenario wording (Spanish, unclear,
  questions, unavailable items, multi-department, tone variants).
- `followups.json`: follow-up openers and closing changes.
- `emails.json`: 40 staff email situations, each with a reply and a quoted
  thread.

Groups use wording texts that share no 7-word run and have low 3-gram overlap.
About a quarter of repeat members are labelled word-for-word copies. Group
members alternate exact and descriptive references to the same thing and
canonical and alternate ways to state the same period. Near misses copy a
member's wording and change the thing in at least 60% of cases and the period
in the rest. The big town's hot topic is the Alder Street water main project in
2026, asked in residents' own words.

### Profiles

`profiles/big.json` and `profiles/small.json` hold all town facts and counts:
names, streets, offices, staff, vendors, projects, topics, sensitive samples,
rules, document kind counts, file formats, scenario counts, burst definitions
and the CI overrides.

## Known limits

- Minutes repeat one sentence frame.
- The masked paragraph share is just under the 5% limit in some kinds.
- Private facts sit on labelled lines with repeated wording.
- The unclear requests come from about 10 texts.
- A few small-town minutes name street projects of the big town.
- The root `tests/` folder is not run by CI, so run these tests by hand.
- PNG, JPEG and TIFF request files cannot be read back here; the text gates
  check them from the text the generator wrote through the in-memory
  `request_output.LAST_REQUEST_TEXTS` debug hook, which is not saved in the
  output. On a set folder alone, the gates skip request files whose text cannot
  be read.

- There is no tesseract on the build machine. Image files (`.png`, `.jpg`,
  `.tiff`) and image-only PDFs cannot be OCR-tested here, and `pytesseract` is
  not installed by this fixture. Their pixels have drawn text and a straight
  watermark; the same watermark is also stored in image metadata. Tests only
  parse text-bearing files.
- PDF files use a small built-in text PDF writer (uncompressed text, standard
  Helvetica) because `reportlab` is not a project dependency.
- Small town documents are partly scanned images or image-only PDFs with a
  little rotation and noise. The file names are inconsistent on purpose.
- Sensitive placements are short exact facts inside realistic sentences in
  text-bearing documents so tests can check them without OCR. Every placement
  is recorded in `sensitive.jsonl` by the same helper that supplies the text.
- Requests in `backlog.csv` exist only there and have no separate intake file.
- Requests ask only about periods that ended before the July 2027 request
  window, so future-period requests are zero.
- Scenario shares and counts are approximate design targets; exact counts are
  in the profile files.
- An independent writer will compute expected product results later.
