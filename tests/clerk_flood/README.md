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

The same command produces the same bytes on Windows and Linux. Text files use
LF line endings, docx/xlsx zip entries have fixed timestamps, dates are fixed,
and no model or network call is made. `tests/clerk_flood/.gitattributes` keeps
Git from changing bytes in the committed CI sets.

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
                                    businesses, projects, permits, cases, senders)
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
  text is sensitive (`true`) or a non-sensitive look-alike (`false`).
- `requests.jsonl`: id, intake file or backlog row, received time with offset,
  sender id, origin (`person`, `person_with_ai`, `script`), scenario, group id,
  near-miss link, legal path, departments, planted answer document ids, clear
  flag, and planted flags such as after 3 pm, weekend, holiday, office closed
  and the repeated DST hour.
- `groups.jsonl`: group id, topic, subject, detail and ordered member ids.
- `rules.json`: plain state rules copied from the project brief, each with its
  citation and `"checked": "2026-12-22"`.

### Profiles

`profiles/big.json` and `profiles/small.json` hold all town facts and counts:
names, streets, offices, staff, vendors, projects, topics, sensitive samples,
rules, document kind counts, file formats, scenario counts, burst definitions
and the CI overrides.

## Limits

- There is no tesseract on the build machine. Image files (`.png`, `.jpg`,
  `.tiff`) and image-only PDFs cannot be OCR-tested here, and `pytesseract` is
  not installed by this fixture. Their pixels have drawn text and a straight
  watermark; the same watermark is also stored in image metadata. Tests only
  parse text-bearing files.
- PDF files use a small built-in text PDF writer (uncompressed text, standard
  Helvetica) because `reportlab` is not a project dependency.
- Small town documents are partly scanned images or image-only PDFs with a
  little rotation and noise. The file names are inconsistent on purpose.
- Sensitive placements are short exact lines planted into text-bearing
  documents so tests can check them without OCR.
- Requests in `backlog.csv` exist only there and have no separate intake file.
- Scenario shares and counts are approximate design targets; exact counts are
  in the profile files.
- An independent writer will compute expected product results later.
