# Paged Records state and search

The Windows app's Records tab used to start with one `GET /desktop/v1/records-state`
answer that held every request in full, plus every notification, publication and
audit entry. That answer grows with the number of requests: with about 5,000 busy
requests it measured about 21.8 MiB, and the app refuses any answer over 16 MiB.

The desktop bridge now offers bounded pages and detail on demand. All routes use
the same native Records session (`X-Townlight-Session`), module and domain checks
as the existing routes.

## Routes

All list routes accept `limit` (default 50, smallest 1, largest 100), an opaque
`cursor` for the next page, and `q` (optional server-side search text, up to 200
characters). Each returns `{"items": [...], "next_cursor": "<opaque>" | null,
"total": <int>}`. The cursor is a keyset over the sort order, so pages do not
repeat or skip rows.

| Route | Items | Order |
| --- | --- | --- |
| `GET /desktop/v1/records-requests` | `RecordsRequestSummary` | `created_at` desc, `id` desc |
| `GET /desktop/v1/records-requests/{request_id}/view` | `RecordsView` (same view as `GET /desktop/v1/requests/{request_id}/view`) | n/a |
| `GET /desktop/v1/records-notifications` | `NotificationView` (same shape as `notification_events`) | `created_at` desc, `id` desc |
| `GET /desktop/v1/records-publications` | `PublicationView` (same shape as `publication_events`) | `created_at` desc, `id` desc |
| `GET /desktop/v1/records-audit` | `AuditView` (same shape as `audit_entries`) | `id` desc |
| `GET /desktop/v1/records-search` | `RecordsSearchItem` (`q` required) | kind rank (`request`, `notification`, `publication`, `audit`), then date desc, then id desc |

`RecordsRequestSummary` keeps the scalar fields the list projection already
showed (`id`, `request_id`, `public_tracking_number`, `requester`,
`requester_contact`, `submitted_via`, `summary`, `status`, `assigned_to`,
`deadline`, `deadline_basis`, `fee_estimate`, and the created / deadline-reviewed /
approved / fulfilled / closed timestamps). Lists in the full view are replaced by
counts: `document_count`, `message_count`, `timeline_count`,
`search_session_count`, `exemption_decision_count`, `fee_line_item_count`,
`release_package_count`, `public_status_event_count`, `clarification_note_count`
and `search_note_count`. Counts are grouped queries over only the request ids on
the page.

## Bounds

- A page has at most 100 items. No list route returns full request detail; detail
  is one call to the view route per opened request.
- Every text field in a paged item is cut:
  - Request summary: `summary` and `fee_estimate` at 1,000 characters; `id`,
    `public_tracking_number`, `requester`, `requester_contact`, `submitted_via`,
    `status`, `assigned_to`, `deadline` and `deadline_basis` at 500.
  - Notifications: `subject` at 500 and `body` at 1,000; `id`, `record_id`,
    `audience`, `channel` and `status` at 500.
  - Publications: `public_payload` at 1,000; `id`, `source_record_id` and
    `payload_hash` at 500.
  - Audit: `summary` and `action` at 500.
  - Search: `id`, `title` and `snippet` at 500, `citation` at 300 and `status` at
    200.
  - `records-state` is not cut; it keeps returning full values.
- `total` is an exact `COUNT(*)` over the same filter as the page (for search,
  over the union of the four sections). It runs one count query per call and does
  not grow the answer size.

## Search coverage

- Requests: request fields plus file evidence, release copies, messages, search
  queries and results, exemption decisions, artifacts, fee line items, public
  status entries, evidence notes and timeline entries. Each related table is
  opened once with `IN (subquery)`, not once per request.
- Notifications: subject, body, audience, channel, status and module.
- Publications: payload, payload hash and legacy id.
- Audit: action, resource id and the `note` field of details (falling back to the
  action).
- Search matches case-insensitive substrings; `%`, `_` and `\` are escaped.

## Compatibility

`GET /desktop/v1/records-state` and `GET /desktop/v1/requests/{request_id}/view`
keep their old shapes and stay available while the app switches to the paged
routes. The notification, publication and audit item builders are shared with
`records-state`, so their JSON names and types are unchanged. No migration is
needed.

## Tests

`backend/tests/test_records_paged_state.py` covers session/domain checks, summary
fields matching the full view and its counts, scalar truncation, newest-first
cursoring, search across related rows and sections, literal `%`/`_` matching,
blank search text, bad limits/cursors on every list route, the old routes' shape
(including uncut publication values), and a 5,000-request busy fixture (with
documents, evidence, copies, timelines, messages, notes, decisions, fee lines,
public status, artifacts, notifications, publications and audit entries) that
walks every page and checks each item is under 4 KiB, each page under 1 MiB, and
search over all four sections stays bounded.
