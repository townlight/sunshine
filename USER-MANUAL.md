## Windows 1.13.0.3 current release

Townlight for Windows 1.13.0.3 is the current signed public beta. See the [release notes](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.13.0.3) and [acceptance record](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md).

Townlight for Windows 1.13.0.3 is a feature update. It adds the Request pile and draft answers to Townlight Records on Windows: a clerk can bring in public records requests from email files, lists, or a read-only mailbox, count due dates under the Colorado and Massachusetts records laws, and draft, approve, and send answers one request at a time. It adds released-before copies, a requester's private page for requests sent from the town website, and optional local-AI help to find repeat requests (off until an administrator turns it on). Townlight Safety 0.1.1 is included as an unpublished `inspections-preview` candidate: it stores approved public information, training records, and aggregate statistics, excludes criminal-justice information, and is not police records. The city website gets fixes for Parks, 311, email preferences, meeting captions, and public records requests. Security fixes stop the Resident/Public walk-up screen from showing other people's records requests and clear staff data when switching to Resident/Public. Townlight Core is 1.3.0.dev4, Townlight Records 1.8.3, Townlight Meetings 1.0.9, and Townlight Code 1.0.11. No module version changed from 1.13.0.2.

For an existing city, make and verify a backup, close Townlight, run the signed Windows 1.13.0.3 MSI, then reopen Townlight under the same Windows account and existing profile. Townlight for Windows 1.13.0.3 was tested on the exact signed installer: a fresh installation and an upgrade from 1.13.0.2 passed in strict mode, and uninstall kept every city data file unchanged. These tests use synthetic data and a test portal, not real city data. See the [acceptance record](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md).

Authorized Records staff signed into the shared Windows workstation should open Records Requests and an existing saved request. Beside the private managed document, choose **Download private attachment**, then choose a new destination file or cancel. Townlight compares the byte count and SHA-256 before saving and reports the destination, count, and hash; protect the workstation copy as private Records evidence, with review and publication kept separate.

## Windows 1.9.2.1 historical shared staff release

Named Records staff could work from a Windows workstation through the city host, attach verified Station copies, and queue only separately approved release copies for portal delivery. This is a Suite integration, not a standalone Records release.

Acceptance used synthetic data and a test portal on the physical Windows host with a clean Windows Sandbox guest on the same PC. It does not establish recovery under another Windows account, on a production portal or in city network operation, direct MSI upgrade from an earlier version, new hardware or broadcast acceptance, or PDF/UA and full assistive-technology review.

[Release and downloads](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.9.2.1) · [Acceptance and limits](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.9.2.1/ACCEPTANCE-Windows-1.9.2.1.md) · [Windows staff workflow guide](https://townlight.github.io/manuals/windows-staff-workflows.html)

### Clerk and operator

1. Install Townlight and complete normal first-run setup with the profile labeled Townlight Inspections candidate (it installs all 23 modules) or a custom selection that includes Meetings and Records (Station is bundled). Finishing setup provisions the bundled recorder, a private database and Windows sign-in task. No PostgreSQL, Python or media-runtime installation commands are needed. Existing installations use Settings → Modules → Townlight Station → **Set up meeting recording**.
2. Keep Windows signed in and the computer awake while recording. The recorder runs in that user's device-access session, independently of the Townlight window. It is not a multi-user server or a full PEG station. Closing the recorder tab does not stop a recording.
3. Sign in with an existing authorized staff account. From Meetings choose **Open / reconnect to meeting recorder**. Select a meeting and its agenda items. In input setup, find devices, choose one camera/capture device and one microphone, and save. Select **Record 10-second input test**. Station starts timing once it captures media, so the first run can take longer than ten seconds. Play the clip to check the picture and sound before recording the meeting. This test clip is temporary and is not a canonical meeting record. Windows camera/microphone privacy settings and exclusive device use still apply. Configured UDP MPEG-TS input remains supported.
4. Start the meeting recording. The default duration limit is eight hours, with a 64 GiB file limit and at least 1 GiB reserved disk space. Admission estimates the configured duration and bitrate. Free space is monitored while recording; low space or a limit requests a graceful stop and displays the reason. These are configured limits. Plan space for the recording, its Records copy and backups. Sleep, sign-out, power failure and unavailable hardware can interrupt capture.
5. An open operator page renews its fifteen-minute session against the current Townlight staff authority. Sign-out, revoked permissions and the underlying staff-session expiry still take effect. Reopen from Townlight to reconnect to an existing recording; reconnect never starts a second recording. Select **Stop recording** to drain and finalize the file.
6. After completion, an authorized Records user selects a request and explicitly attaches the recording. Records streams a separate managed copy and verifies SHA-256, size and provenance; files up to 64 GiB are accepted subject to available space. Attachment is not public release. Review, redaction and publication remain separate Records decisions.

### Administrator and recovery

Station setup uses bundled native dependencies and its existing pinned CivicCast media implementation; it never starts or changes CivicCast or CivicCast Lab. Station runs as a background recorder for the signed-in Windows account, with a private database and a local service that is not exposed to the network. Townlight's existing staff authority remains on its configured Suite origin. Protected settings and database credentials remain in the recorder data directory, under the selected city data location. Setup refuses unrelated nonempty storage or an unrelated task with the same name. Retry setup after correcting readiness errors; inspect the private background, PostgreSQL, API and worker logs when needed.

Use **Check recorder readiness**, **Back up Station**, and **Restore Station backup** in Settings → Modules. Finish queued and active recordings before backup or restore. Backups contain a PostgreSQL dump, recording/ingest files, saved source choices and a SHA-256 member manifest; they omit credentials and native executables. Restore verifies the members, creates a pre-restore recovery copy, and restores into this installation's separately protected database. Recheck input selection afterward. A Suite backup includes a coherent Station backup when paired; it does not copy the running Station database or its secrets. Suite restore preserves that live private directory and applies the included Station backup separately.

```mermaid
flowchart LR
    Staff[Existing Townlight staff authority] --> Operator[Station operator]
    Camera[Camera and microphone or UDP feed] --> Recorder[Per-user background recorder]
    Operator --> Recorder
    Recorder --> Private[Private Station database and recording]
    Private -->|Explicit hash-verified attachment| Records[Records managed copy]
    Records --> Review[Separate review and release decision]
```

[Release and downloads](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.9.2.1) · [Acceptance and limits](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.9.2.1/ACCEPTANCE-Windows-1.9.2.1.md).

Acceptance used synthetic data and a test portal on the physical Windows host with a clean Windows Sandbox guest on the same PC. It does not establish recovery under another Windows account, on a production portal or in city network operation, direct MSI upgrade from an earlier version, new hardware or broadcast acceptance, or PDF/UA and full assistive-technology review.

If Records is unavailable, an administrator uses **Prepare Records** and checks the result before staff attach a completed Station recording. Review the private attachment on the selected Records request. [Windows staff workflows](https://townlight.github.io/manuals/windows-staff-workflows.html).

Townlight for Windows 1.13.0.3 (signed public beta)

The previous [Windows 1.9.0.1 acceptance](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.9.0.1/ACCEPTANCE-Windows-1.9.0.1.md) remains available for its recorder and Records handoff evidence.

- <a href="https://townlight.github.io/manuals/records.html#townlight-records-manual" id="toc-townlight-records-manual">Townlight Records Manual</a>
  - <a href="https://townlight.github.io/manuals/records.html#contents" id="toc-contents">Contents</a>
  - <a href="https://townlight.github.io/manuals/records.html#using-this-manual" id="toc-using-this-manual">Using this manual</a>
  - <a href="https://townlight.github.io/manuals/records.html#beta-identity" id="toc-beta-identity">Beta identity</a>
  - <a href="https://townlight.github.io/manuals/records.html#first-run" id="toc-first-run">First run</a>
  - <a href="https://townlight.github.io/manuals/records.html#daily-workflow" id="toc-daily-workflow">Daily workflow</a>
  - <a href="https://townlight.github.io/manuals/records.html#connected-workflows" id="toc-connected-workflows">Connected workflows</a>
  - <a href="https://townlight.github.io/manuals/records.html#architecture" id="toc-architecture">Architecture</a>
  - <a href="https://townlight.github.io/manuals/records.html#fees-messages-notifications-and-local-intake" id="toc-fees-messages-notifications-and-local-intake">Fees messages notifications and local intake</a>
  - <a href="https://townlight.github.io/manuals/records.html#technical-specifications" id="toc-technical-specifications">Technical specifications</a>
  - <a href="https://townlight.github.io/manuals/records.html#configuration-and-administration" id="toc-configuration-and-administration">Configuration and administration</a>
  - <a href="https://townlight.github.io/manuals/records.html#api-and-integration-examples" id="toc-api-and-integration-examples">API and integration examples</a>
  - <a href="https://townlight.github.io/manuals/records.html#mcp-and-automation-boundary" id="toc-mcp-and-automation-boundary">MCP and automation boundary</a>
  - <a href="https://townlight.github.io/manuals/records.html#security-and-permissions" id="toc-security-and-permissions">Security and permissions</a>
  - <a href="https://townlight.github.io/manuals/records.html#backup-recovery-and-maintenance" id="toc-backup-recovery-and-maintenance">Backup recovery and maintenance</a>
  - <a href="https://townlight.github.io/manuals/records.html#troubleshooting" id="toc-troubleshooting">Troubleshooting</a>
  - <a href="https://townlight.github.io/manuals/records.html#verified-workflows-and-limits" id="toc-verified-workflows-and-limits">Verified workflows and limits</a>
  - <a href="https://townlight.github.io/manuals/records.html#terms-of-service-and-license" id="toc-terms-of-service-and-license">Terms of service and license</a>
  - <a href="https://townlight.github.io/manuals/records.html#glossary" id="toc-glossary">Glossary</a>
  - <a href="https://townlight.github.io/manuals/records.html#alphabetical-subject-index" id="toc-alphabetical-subject-index">Alphabetical subject index</a>
  - <a href="https://townlight.github.io/manuals/records.html#source-and-document-control" id="toc-source-and-document-control">Source and document control</a>

# Townlight Records Manual

## Earlier release: shared meeting imports · Windows 1.8.1.1

Windows 1.8.1.1 added shared meeting imports for 31 source families, with 34 supported source/format pairs. Installed Windows Sandbox checks exercised preview, save and durable readback using public captures and fixtures, plus the documented Townlight handoffs. These checks do not establish automatic discovery on every live portal or a complete retest of every module.

[All 31 sources, formats and handoffs](https://townlight.github.io/manuals/meeting-imports.html) · [Installed acceptance](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.8.1.1/ACCEPTANCE-Windows-1.8.1.1.md).

The release acceptance summary and corresponding-source archive identify the exact packaged component sources, artifact hashes and installed evidence for Windows 1.13.0.3.


**Townlight Beta 1** · Windows 1.13.0.3 documentation

## Contents

- [Using this manual](https://townlight.github.io/manuals/records.html#using-this-manual)
- [Beta identity](https://townlight.github.io/manuals/records.html#beta-identity)
- [First run](https://townlight.github.io/manuals/records.html#first-run)
- [Daily workflow](https://townlight.github.io/manuals/records.html#daily-workflow)
- [Connected workflows](https://townlight.github.io/manuals/records.html#connected-workflows)
- [Architecture](https://townlight.github.io/manuals/records.html#architecture)
- [Fees messages notifications and local intake](https://townlight.github.io/manuals/records.html#fees-messages-notifications-and-local-intake)
- [Technical specifications](https://townlight.github.io/manuals/records.html#technical-specifications)
- [Configuration and administration](https://townlight.github.io/manuals/records.html#configuration-and-administration)
- [API and integration examples](https://townlight.github.io/manuals/records.html#api-and-integration-examples)
- [MCP and automation boundary](https://townlight.github.io/manuals/records.html#mcp-and-automation-boundary)
- [Security and permissions](https://townlight.github.io/manuals/records.html#security-and-permissions)
- [Backup recovery and maintenance](https://townlight.github.io/manuals/records.html#backup-recovery-and-maintenance)
- [Troubleshooting](https://townlight.github.io/manuals/records.html#troubleshooting)
- [Verified workflows and limits](https://townlight.github.io/manuals/records.html#verified-workflows-and-limits)
- [Terms of service and license](https://townlight.github.io/manuals/records.html#terms-of-service-and-license)
- [Glossary](https://townlight.github.io/manuals/records.html#glossary)
- [Alphabetical subject index](https://townlight.github.io/manuals/records.html#alphabetical-subject-index)
- [Source and document control](https://townlight.github.io/manuals/records.html#source-and-document-control)

## Using this manual

Townlight Records helps records officers, clerks and authorized reviewers. Records manages request intake, responsive evidence, review and the final response. Material received from another Townlight product is evidence for a request. Records separately controls release decisions, response approval, exports and fulfillment.

Staff should begin with First run and Daily workflow. Administrators should also read Architecture, Technical specifications, Configuration, Security and Recovery. Developers should use the exact API/data dictionary and examples. The table of contents and alphabetical subject index link to the relevant sections in the HTML edition; the PDF preserves headings and searchable text. An editable Word edition is included with the same documentation companion.

## Beta identity

| Identity | Value |
|----|----|
| Documentation | Townlight Beta 1 |
| Windows MSI version | 1.13.0.3 |
| Product component | townlight-records 1.8.3 |
| Principal import package | townlight_records |
| Native desktop source version | 1.13.0-3 |
| Published MSI checksums | [SHA-256 checksums](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/SHA256SUMS-Windows-1.13.0.3.txt) and [Windows acceptance summary](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md) |
| Current owned software license | Apache-2.0 (code) · CC BY 4.0 (documents) |
| Acceptance composition | Townlight for Windows 1.13.0.3 was tested on the exact signed installer: a fresh installation and an upgrade from 1.13.0.2 passed in strict mode, and uninstall kept every city data file unchanged. These tests use synthetic data and a test portal, not real city data. |

## First run

### Fresh installation

For a new city, install the signed Townlight Windows 1.13.0.3 MSI and complete first-run under the intended named Windows account with an empty database and a new profile. Current release acceptance: [Acceptance and limits](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md).

1.  Download the signed MSI, matching source companion and checksums from the [public Windows release](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.13.0.3).
2.  Verify the MSI hash and Authenticode publisher before installation. See the [Windows acceptance summary](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md) for the tested setup.
3.  Launch Townlight under the intended Windows account and choose storage folders. On the setup screen, choose the profile labeled **Townlight Inspections candidate** (it installs all 23 modules): Core, Records, Meetings, Code, Access, Notice, Zoning, Planning, Permitting, Inspections, Boards & Commissions, Contracts, Procurement, Data, Budget, Grants, 311, Communications, Parks, Utilities, Library, Elections and Safety.
4.  Enter the city profile, time zone and contacts. Create the first named local administrator, sign in and choose protected backup storage. **Continue without local AI** is valid for the deterministic workflows.
5.  Select **Run Health Check**, then choose **Finish setup**; in System Health, if **Prepare Records** appears, choose it and follow its prompts, otherwise skip it.
6.  Create named staff through Settings. Import authorized sources using each product’s source library. All examples in this package are synthetic; they are not municipal authority.
7.  Set up Station during first run with the profile labeled Townlight Inspections candidate or with Meetings and Records selected. On an existing installation, open Settings → Modules → Townlight Station → Set up meeting recording. Configure vision explicitly only if automatic photo drafting is selected.

## Daily workflow

<span id="workflow-1"></span>

### 1. Receive and identify the request

Create the request with its requester, description and recorded deadline basis. Save it and retain the request identifier. Record assignment, clarification and work in the request history.

<span id="workflow-2"></span>

### 2. Find responsive evidence

Search only the permitted sources. Inspect the source title, date, citation, visibility and version before attaching responsive material. Open the saved attachment to confirm that it is the intended evidence.

<span id="workflow-3"></span>

### 3. Preserve the original

Keep original bytes and their hash. Add a separately reviewed release-ready or redacted copy when needed. Renaming a private file does not remove private content.

<span id="workflow-4"></span>

### 4. Record each release decision

Explicitly record release, redact or exempt for the relevant document, with the applicable reason and source. Do not treat an AI suggestion or another product’s review as the Records legal decision.

<span id="workflow-5"></span>

### 5. Draft and approve

Draft the response and review the selected attachments. Record approval of the exact response text. Editing that text changes its hash and requires a new approval.

<span id="workflow-6"></span>

### 6. Export both artifacts

Export the approved response and the release package. If release is refused, inspect the missing decision, approval or source-permission message. Resolve that condition before trying again.

<span id="workflow-7"></span>

### 7. Fulfill and retain

Use the explicit fulfillment action only after checking the outgoing artifacts. Retain the response, package and history. A preview, attachment or export by itself does not fulfill the request.

### Working safely

Use your own named account and save before leaving a screen. A saved draft is durable; unsaved form text may not be. If a write has an unknown result, reopen its record before repeating it.

Read source jurisdiction, dates, citation, version and visibility. A copied source hash identifies exact bytes, not their legal applicability. If a source changes or permission is removed, resolve the source problem rather than substituting stale cached content.

Keep originals and derivatives separate. Review the intended audience before export. A public summary excludes private fields only through the applicable copy contract and your review. A renamed private packet is still private content.

Drafting, review, approval, attachment, export, fulfillment and publication are separate operations. A Townlight workpaper does not itself adopt law, issue a permit, impose a fine or release a records response. The responsible staff member records the applicable decision.

### Request pile (Windows 1.13.0.3)

In Windows 1.13.0.3, desktop build 1.13.0-3. Not in Windows 1.13.0.2. No real Microsoft 365 or Google mailbox has been tried for mailbox sign-in yet.

Townlight Records adds a **Request pile** tab under **Records Requests**. It puts many open-records requests in one list, shows what is due first, and suggests repeats and marks for a person to decide. It uses no AI unless an administrator turns on the optional local AI that finds more repeats.

- **State law and due dates.** On the first visit, choose the law your town follows: **Colorado Open Records Act** (3 working days, C.R.S. 24-72-203(3)(b)) or **Massachusetts public records** (10 business days, M.G.L. c. 66 s. 10), or choose **My state is not in this list** and set each due date by hand. Townlight counts a due date from the date the request arrived and shows the count; it does not make an extension. You can change the law later in **Settings**.
- **Add requests.** Choose **Add requests** and bring in requests from saved email files (`.eml`), lists (`.csv`, `.xlsx`), text (`.txt`), pictures (`.png`, `.jpg`, `.tif`) or PDF (`.pdf`) files, up to 200 files or 24 MB at a time, or choose **Read the mailbox** to read new messages from a read-only mailbox. The Microsoft 365 and Google mailbox sign-in screens are in this release; no real Microsoft 365 or Google mailbox has been tried yet. Townlight never moves, marks, answers or deletes mail, and sends nothing during an import.
- **Repeats and marks.** Townlight suggests piles labeled **Same request** or **Same subject**, and marks for **Too vague**, **We do not keep this** (from the town's own list in **Settings**) and **A person must read this**. Townlight only suggests; a person confirms or dismisses each pile and mark. It finds many repeats, but not all; use search to look for more.
- **Optional local AI.** **Find repeats with a local AI** is off until a Townlight administrator turns it on in **Settings**. It runs on the city computer and only suggests piles, which a person still confirms or dismisses. There is no switch for one single request.
- **Copies released before.** After a request is answered with a copy, a named person can say whether anyone who asks may have that copy. A released copy is offered for a later request only after a person decides it fits that requester today; Townlight attaches, approves and closes nothing by itself.
- **Requests from the town website.** When the town takes requests on its website, a clerk can put the answer and ticked released copies on the requester's private page for 7, 14, 30, 60 or 90 days, take them back, or make a new private link. Townlight sends no email; tell the requester in your usual way. If the requester already saved a file, Townlight cannot remove it.
- **After a restore from a backup.** Townlight does not turn the connection to the town website off by itself; there is no in-app off-switch (**Turn off** in **Settings**, **Town website** closes new requests only). After restoring an older backup, check each request that has a private page before using the website pages again: an answer or file taken back after the backup can return on a private page, and a private link made after the backup stops opening (an old private link that was replaced after the backup stays closed). Read each private page, take back anything that came back, and make a new private link for each request whose link stopped opening. Ask city IT to run `python manage.py requeue_records_requests --since <day>` on the town website server and wait for the next records state.
- **Two clerks at the same time.** Two clerks can use the pile at the same time. If someone else saved a change first, the screen keeps your typing or choices and asks you to reload; it does not overwrite the other person's work.
- **What it does not do.** It sends no letter and no email, answers nothing by itself, closes nothing by itself, deletes nothing, and does not change the mailbox. It uses no AI unless your town turns it on. It does not find all repeats, cannot know that a record does not exist, and does not know your state's rules for a letter or who a released copy is about. The law can change; check the rule.

Read the [request pile guide](https://github.com/townlight/townlight/blob/main/docs/windows-records-request-pile.md) for the buttons, due dates and limits.

## Connected workflows

Receives selected evidence from Meetings, Code, Zoning, Planning, Permitting, Inspections and Station. Station originals are locked private evidence. A product’s public copy remains subject to the Records response workflow.

### Windows 1.9.2.1 shared staff and portal release

The signed Windows 1.9.2.1 release let named Records Staff work from a Windows workstation with the city host. Staff can attach a completed private Station recording using its ID and verified hash, prepare separate original and release copies, and review the current response. Approval compares the current draft with the reviewed version, so a stale draft is refused. The existing City Staff and Local Admin roles keep only the actions already allowed to them; Code Staff receives no shared Meetings or Records authority.

Fulfillment alone does not authorize publication. Staff separately approve the exact eligible release copy or council packet revision for the separately deployed portal. The host queues that action through sign-out, retries after an outage or restart, and reports confirmed status in Meetings; correction and withdrawal apply to the selected item. The shared-host publisher is included in Windows 1.9.2.1; the Townlight Portal server remains a separate deployment. Read the [Windows 1.9.2.1 staff workflow guide](https://townlight.github.io/manuals/windows-staff-workflows.html), [shared staff guide at the signed source commit](https://github.com/townlight/townlight/blob/1bc45be5a14aa969e53b87b1cef1f278dadc79a4/docs/installer/windows-shared-staff.md), and [Portal guide at the final candidate documentation commit](https://github.com/townlight/townlight/blob/1bc45be5a14aa969e53b87b1cef1f278dadc79a4/docs/portal/guide.md). Acceptance used a synthetic portal and a clean Windows Sandbox guest on the same physical host.

| Direction | Material |
|----|----|
| Input | A request description and requester, authorized source documents, explicit cross-product evidence selections and a reviewer’s decisions. |
| Output | A retained request history, reviewed attachments, approved response text and a release package after the applicable release checks. |

### Product boundary

The selected staff workflow is accepted. A resident internet deployment, every jurisdiction’s requirements, complete federation and exhaustive redaction/accessibility behavior are not certified by that acceptance. SMTP code exists; logging a message or outbox entry does not establish email delivery.

## Architecture

<figure>
<img src="https://townlight.github.io/assets/records-architecture.svg" alt="Townlight Records architecture and evidence flow" />
<figcaption aria-hidden="true">Townlight Records architecture and evidence flow</figcaption>
</figure>

The drawing shows the principal staff/evidence path. Native commands carry trusted identity to Python business services; PostgreSQL and retained original files hold durable state. A downstream copy does not silently transfer decision authority. Station has its own configured authority/media boundary, database and mutable files. The connected-workflow text supplies the drawing’s reading order and accessibility alternative.

## Fees messages notifications and local intake

### Record a fee line or waiver

Open the saved request’s existing fee controls. Enter the description, adopted schedule/source basis and exact amount in dollars and cents. Save and reopen the request. Inspect the fee line items, fee status and the resulting estimate. The native line validator accepts positive exact cents; additional fractional cents, negative values and a zero line are refused.

To waive the request fee, record the actual waiver reason and save through the waiver control. Reopen the request and confirm waived status and the zero-dollar waiver explanation. Adding a later line preserves the waiver in the current workflow; do not assume it reinstates a payable balance. These are Records workflow amounts and decisions, not an official permit-fee calculator or payment service.

Command payload examples are in the Records API reference. After either operation, read the request again; a saved amount does not approve or fulfill the response.

### Save staff and requester messages

In the saved request, enter a message and use its explicit send/save action. The native `add-records-message` command’s payload uses `requestMessageBody`, for example “Synthetic clarification received.” Inspect the retained message/timeline and intended audience before repeating the action. A persisted staff message or locally queued notification does not prove an email reached a requester. For a clarification requiring a response, retain the clarification note and keep the request’s actual status distinct from completion.

### Configure templates and inspect the outbox

Administrators use the existing `/notifications/templates` create/list/update API under the application’s real authenticated authority. A template supplies `event_type`, `channel` (default `email`), `subject_template` and `body_template`. Use the event name actually produced by the selected workflow and the variables it supplies; template existence alone does not cause that event to be emitted. Staff inspect `/notifications/log` for recipient, rendered content, status and error information.

The existing delivery function is `app.notifications.smtp_delivery.deliver_queued_notifications(session)`. A technical operator invokes it only in the matching configured application environment, with an application-owned async session. It processes **queued email** entries, commits `sent` or `failed` status, and returns counts. Missing SMTP configuration returns `reason: smtp_not_configured`. Missing rendered subject/body or recipient is a failure, not delivery.

SMTP settings are `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` and `SMTP_USE_TLS`. Keep secrets in protected process configuration. Inspect the actual setting names/defaults in that reference before selecting a mail server. This beta does not retry a failed email automatically and has no native “Retry email” button; failed rows are not sent again by the queued delivery loop. Preserve the error and resolve the cause through the supported process. The native notification “sent” acknowledgement is not an SMTP transmission receipt. External mail remains a separately selected deployment configuration, not a requirement to send email during synthetic development.

### Exercise existing local public intake and tracking

This is the existing local contract, not a new internet portal deployment. Under the application’s configured portal posture, a resident intake request can be submitted through the public request API described in the API reference. Retain the returned tracking information privately. `POST /desktop/v1/public/lookup` requires **both** `trackingNumber` and matching `requesterContact`; it returns the permitted public status rather than staff notes. `/desktop/v1/public/messages` additionally requires `publicRequestMessage`. Read the status/response detail and treat a portal-mode or identity refusal as a refusal. Do not remove that gate, expose tracking/contact values in logs or assume that changing `PORTAL_MODE` commissions a public website. Named staff still use their own authenticated workspace.

Source contracts: the Records desktop bridge schemas and request workflow, notification service/router/SMTP delivery, and the public desktop bridge routes. Full outer command shapes and endpoint authentication remain in the Records API reference.

## Technical specifications

### Runtime and storage

The 1.9.1.1 physical Station camera and microphone test applies only to that historical release. Current Windows 1.13.0.3 acceptance is documented in the release summary. Its native shell uses **Rust 2021, Tauri 2 and Microsoft WebView2**; browser assets are JavaScript built with **Vite 8.4.2**. This describes the native desktop frontend; Station has a separate React operator, specified below or in its product manual. Canonical business workflows use bundled **CPython 3.13.5, FastAPI, Pydantic, SQLAlchemy and Alembic**, with **PostgreSQL 17 / PostGIS** and managed original files. Bundled dependency versions are recorded with the release evidence. Package minimum Python requirements can differ from the bundled executable; the metadata reference preserves both. No stack rewrite is implied by the beta label.

The native transport is fixed to loopback `127.0.0.1:15480`; PostgreSQL uses the configured local runtime port (default `15432`). Optional local model service defaults to `127.0.0.1:15434`. Those are deployment defaults, not internet endpoints. The runtime has health, module and readiness endpoints; readiness is stronger than process existence. The task queue is the existing local Core task infrastructure, not an assertion that a separate Redis service is required for this desktop composition.

The default native profile is `%LOCALAPPDATA%\CivicSuite`; the historical directory name remains part of compatibility. Do not rename it to Townlight. A configured `TOWNLIGHT_PROFILE_ROOT` must be absolute. Local configuration and secrets live under that profile; protected managed files and database state must be backed up coherently. Source/runtime identity is distinct from a product’s display label.

### Data and consistency

Requests; assignments and deadlines; search sessions; evidence attachments and original hashes; release copies; exemption decisions; messages; fee line items; response approvals; export artifacts and audit events.

Versioned saves use expected prior revision identifiers where defined. Reopen and reconcile on conflict. Exact exports and handoffs use source IDs, current visibility, revision and SHA256. Review belongs to the saved revision and does not transfer silently to edited text. Database changes use the owning product’s migrations; a request or readiness check is not an authorization to mutate schema.

### Capacity and platform statements

This beta has synthetic single-profile workflow evidence. It does not have a published benchmark for concurrent staff capacity, minimum RAM/CPU, large-source limits or a field SLA. Do not turn a developer machine’s specification into a supported minimum. The release download lists the exact MSI size; allow additional disk for extracted runtime, database, originals, exports, media and backups. Select equipment/storage after sizing those actual workloads.

The exact [runtime payload lock](https://townlight.github.io/reference/runtime-payload-lock.json) records pinned files, sizes and hashes. The [component metadata](https://townlight.github.io/reference/component-metadata.json) records shipped dependency declarations. These references are more precise than a manually copied dependency list. Third-party and historical license notices must accompany their matching payloads.

## Configuration and administration

### Native deployment configuration

Use Setup, Settings and System Health for supported staff operation. Administrators provision folders, backup storage, named accounts and the city profile. Select the profile labeled **Townlight Inspections candidate** (it installs all 23 modules) for the bounded desktop composition, including Access and Notice. Station remains a separate service boundary. Do not use a standalone product’s demo server as a substitute for the installed workspace.

Technical deployments use `TOWNLIGHT_PRODUCT_PROFILE`, `TOWNLIGHT_PROFILE_ROOT`, `DATABASE_URL`, `TOWNLIGHT_RUNTIME_PORT`, `PORTAL_MODE` and the runtime-managed secret files. Treat database URLs and native session proofs as secrets. The installed native domain runtime explicitly refuses non-loopback binding. `PORTAL_MODE=private` is the accepted posture; changing it does not by itself commission an internet portal, authentication provider or reverse proxy.

The isolated documentation exporter sets a fictional profile and unusable synthetic database origin only to read schemas; those values are not deployment configuration. Keep deployment values in the intended process/account scope. An already-running process does not automatically inherit later environment edits.

### Communications and review configuration

SMTP settings include host, port, username/password, sender address and TLS choice. Configure and verify actual delivery only for a deployment that selects external mail. Connector host allowlists and encrypted data-source configuration are separate controls. Records fee schedules concern the records workflow; they do not authorize Permitting to calculate an official permit fee. Keep resident portal posture and self-registration separate from named local staff setup.

## API and integration examples

### Native command example

The following JavaScript belongs in the existing trusted Townlight frontend/development environment with `invoke` imported from `@tauri-apps/api/core`. It is not a command for an arbitrary web page or an instruction for nontechnical staff. IDs must come from records created in an isolated synthetic exercise.

``` javascript
import { invoke } from '@tauri-apps/api/core';
const result = await invoke('records_domain_request', {request: {operation: 'view', request_id: requestId}});
console.log(result);
```

### Trusted local HTTP example

An administrator/developer can inspect an already-configured isolated runtime from a trusted local process. This PowerShell example reads the signed-in synthetic profile’s existing proof into memory; it does not create a user, seed a session, reveal the proof in output or bypass a permission check. Do not use real city data in development examples. A read response does not prove approval or publication.

``` powershell
$profilePath = Join-Path $env:LOCALAPPDATA 'CivicSuite'
$sessionPath = Join-Path $profilePath 'config\local-session.json'
$session = Get-Content -LiteralPath $sessionPath -Raw | ConvertFrom-Json
$headers = @{ 'X-Townlight-Session' = $session.session_hash }
Invoke-RestMethod -Uri 'http://127.0.0.1:15480/desktop/v1/records-state' -Headers $headers
Remove-Variable session, headers
```

### A synthetic write with subsequent readback

This example demonstrates the existing Meetings HTTP contract in an isolated exercise. It is intentionally fictional. It does not start a service. Its authentication setup is included so it can be run independently under the signed-in synthetic account. If a write times out, inspect current records before repeating it.

``` powershell
$profilePath = Join-Path $env:LOCALAPPDATA 'CivicSuite'
$sessionPath = Join-Path $profilePath 'config/local-session.json'
$session = Get-Content -LiteralPath $sessionPath -Raw | ConvertFrom-Json
$headers = @{ 'X-Townlight-Session' = $session.session_hash }
$body = @{
  title = 'Synthetic documentation exercise'
  scheduled_start = '2026-11-05T18:00:00-07:00'
  location = 'Synthetic room'
  meeting_type = 'regular'
} | ConvertTo-Json
$meeting = Invoke-RestMethod -Method Post `
  -Uri 'http://127.0.0.1:15480/desktop/v1/meetings/meetings' `
  -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod `
  -Uri ('http://127.0.0.1:15480/desktop/v1/meetings/meetings/' + $meeting.id) `
  -Headers $headers
Remove-Variable session, headers
```

This write requires Meetings to be enabled and the signed-in staff role to permit it. It is a cross-suite integration example; for this product’s request models, use the complete technical reference below.

### Complete technical contract

Read the [Records API reference](https://townlight.github.io/api/records.html) for every documented operation, request field, constraint, response declaration and source supplement. Download the [OpenAPI JSON](https://townlight.github.io/api/records-openapi.json) for tools. For Station this is the suite-side schema only; its separate service contract is documented in the API supplement. The [reference directory](https://townlight.github.io/reference/index.html) includes configuration/source inventories, dependency declarations, native command contracts, MCP signatures and candidate evidence.

## MCP and automation boundary

No direct product MCP server is exposed by the accepted Townlight desktop or Station boundary. Do not configure an invented `townlight mcp` command or assume an AI client has staff permissions. The integration surfaces for this beta are native IPC, the documented HTTP APIs, source bundle imports, exact exports and the existing Station CLI.

The bundled transcription code includes a **optional transcription adapter** as a separate source capability. It offers job-based `transcribe_media`, `get_transcript`, `list_jobs`, `get_job_status` and `export_transcript`, and additional tools declared in that adapter. It uses stdio first and optional Streamable HTTP, with the MCP SDK as an optional extra. It is not automatically launched, authenticated as Townlight staff or accepted as a Townlight product MCP deployment. This documentation does not add such a service.

For a transcription client already provisioned separately, an illustrative tool call is:

``` json
{"name":"get_job_status","arguments":{"job_id":"synthetic-existing-job-id"}}
```

Use a job ID returned by that transcription service. This example does not create a Townlight record or bypass its review/Records handoff. The exact optional adapter tool signatures are supplied in the [MCP source reference](https://townlight.github.io/reference/mcp.html). This optional transcription adapter does not turn Station meeting capture into live speech recognition.

## Agent-Ready discovery and operator controls

### For staff and non-technical readers

Townlight Records follows the ForkCommons Agent-Ready Standard v1.0. Public AI assistants can read only a small, clearly listed public surface: the health check, the portal mode (`public` or `private`), the public OpenAPI description, and the crawler/assistant guides. They cannot sign in, open requests, read documents, change policy, or release records. An administrator can turn public agent access off at any time; when it is off, those public agent pages return a refusal while staff and residents keep working normally (the website's own portal-mode check is separate from the agent surface). Delegated AI operators are off by default and require an administrator to create a named token (optionally with an expiration). Every delegated tool call is written to an audit log except `ping`, which is counted in memory, and revoking the token stops access immediately.

### For technical administrators

- **Tagged Windows release `townlight-windows-v1.13.0.3` (`1.13.0.3`):** Level 1. `install-manifest.json` records the signed MSI, checksums, silent install (`msiexec /i Townlight-Windows-x64-1.13.0.3.msi /qn /norestart`), headless bootstrap, and `/health`. It ships Townlight Records 1.8.3 with Townlight Core 1.3.0.dev4.
- **Unreleased `master` (Townlight Records 1.8.3 + Townlight Core 1.3.0.dev6):** Level 3. Mounts `/robots.txt`, `/llms.txt`, `/api/v1/public/openapi.json`, `/api/v1/public/portal-mode`, operator routes `/api/v1/agent/policy`, `/api/v1/agent/tokens`, `DELETE /api/v1/agent/tokens/{token_id}`, `/api/v1/agent/audit`, and the JSON-RPC endpoint `POST /api/v1/agent/mcp`. The web frontend keeps using `GET /config/portal-mode`, which is outside agent policy and rate limiting.
- **Defaults and environment overrides:** public agent read access ON (`TOWNLIGHT_RECORDS_PUBLIC_AGENTS_ENABLED`), AI training OFF (`TOWNLIGHT_RECORDS_AI_TRAINING_ALLOWED`), delegated agents OFF (`TOWNLIGHT_RECORDS_DELEGATED_AGENTS_ENABLED`), rate limit 60 per minute (`TOWNLIGHT_RECORDS_AGENT_RATE_LIMIT_PER_MINUTE`, valid `1..=600`). Unrecognized boolean values fail closed to `false`; invalid rate limits reset to `60`. The policy and hashed tokens live in the Agent Access sidecar (`TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH`, desktop profile `agent-access/townlight-records.json`, or `%LOCALAPPDATA%\CivicSuite\agent-access\townlight-records.json`); a corrupt sidecar is quarantined and fails closed. Environment variables seed the policy only when the sidecar is first created; once the settings file exists, the saved file wins.
- **Operator controls are human-only:** policy, token, and audit routes require an authenticated Townlight Records administrator session and reject `tl_agent_...` Bearer tokens with `403`. On unreleased `master` these controls are API-only; a dedicated Agent Access UI panel or CLI is pending.
- **Delegated MCP tools:** `records_health` and `records_portal_mode` (both require scope `read`). Tokens are shown once, stored as SHA-256 hashes, compared in constant time, and recorded in the bounded audit log with `token_id`, `token_name`, `method`, `path_or_tool`, `outcome`, and `status_code`; `ping` calls are counted in memory only.

### Architecture

```mermaid
flowchart LR
    A["Public AI client"] --> D["/robots.txt, /llms.txt, /api/v1/public/openapi.json"]
    A --> P["/api/v1/public/portal-mode, /health"]
    O["Human administrator session"] --> C["/api/v1/agent/policy, tokens, audit"]
    G["Delegated agent (Bearer tl_agent_...)"] --> M["POST /api/v1/agent/mcp"]
    D --> S["AgentAccessStore sidecar (policy, hashed tokens, audit)"]
    P --> S
    C --> S
    M --> S
    W["Resident web frontend (/config/portal-mode)"] --> F["Web portal route (outside agent policy)"]
    H["Staff and resident routes"] --> X["Human-only gate: rejects tl_agent_ Bearer tokens"]
```

See [`docs/AGENT-API.md`](docs/AGENT-API.md) and [`docs/llms.txt`](docs/llms.txt) for the complete contract.

## Security and permissions

Use your own named account and save before leaving a screen. A saved draft is durable; unsaved form text may not be. If a write has an unknown result, reopen its record before repeating it.

Read source jurisdiction, dates, citation, version and visibility. A copied source hash identifies exact bytes, not their legal applicability. If a source changes or permission is removed, resolve the source problem rather than substituting stale cached content.

Keep originals and derivatives separate. Review the intended audience before export. A public summary excludes private fields only through the applicable copy contract and your review. A renamed private packet is still private content.

Drafting, review, approval, attachment, export, fulfillment and publication are separate operations. A Townlight workpaper does not itself adopt law, issue a permit, impose a fine or release a records response. The responsible staff member records the applicable decision.

The native session is validated and mapped to a persisted SQL identity. An editable actor/reviewer label is not authentication. Product/module permissions and source visibility apply at the server boundary. Revoked/unavailable authority fails closed for new Station operations; a previous permission result is not a perpetual authorization.

Use protected local folders, account permissions and credential storage. Never include the native session file, database passwords, provider keys or unredacted support bundles in a public issue or generated public documentation. A local public view is not automatically a secured internet deployment. Keep network exposure and real equipment acceptance specific to the chosen beta site.

## Backup recovery and maintenance

Save work and use Core’s canonical **Backup Now** before maintenance. That operation stops writers. Preserve the coherent profile/database/document backup and its receipt, then use **Start** to resume. A source export is not a full backup.

Use **Restore Latest Backup** through the supported controls. If the result says **Restore needs service start**, use **Start**, then **Check**, and reopen a known record. Do not repeat restore merely because services need to start. The [Windows 1.6.0.1 Beta 1 fresh-install acceptance](https://github.com/townlight/townlight/releases/tag/townlight-beta-1) verified that a fulfilled request survived restore and a post-backup marker did not.

Keep Station’s dedicated database and media evidence together in its own backup. Core’s native-profile backup must not be assumed to include an external Station data directory. Stop writers during a coordinated backup. Preserve failed media attempts and logs.

On failure, record the time, selected composition, component/installer versions and exact message. Check System Health for stopped, starting, ready or failed dependencies. Use the existing Retry control after readiness; do not create duplicate business records to refresh a stale view. Share only a redacted diagnostic bundle. Preserve secrets, original evidence, recovery material and unrelated installations.

## Troubleshooting

| Symptom | Likely meaning | Next action |
|----|----|----|
| Workspace absent | Wrong product composition or unavailable canonical runtime. | Check selected composition; activate through Prepare Records; wait for readiness. |
| Cannot sign in / 401 | Missing or expired named account session. | Sign in normally; reopen a Station launch ticket if applicable. |
| Permission denied / 403 | Account, module, source or browser-origin permission. | Ask the authorized administrator to inspect the intended permission; do not invent role headers. |
| Save conflict / 409 | The saved revision, expected source hash or lifecycle changed. | Keep edits, reopen current state and reconcile deliberately. |
| Invalid input / 422 | Required field, format, geometry, source envelope or state is invalid. | Read the field detail and correct the input/source; preserve originals. |
| Service unavailable / 503 | Database, schema, connected source or configuration unavailable. | Inspect System Health and the named dependency. Preserve work; retry only after readiness. |
| Export refused | Missing exact review, approval, audience or source authorization. | Read the refusal and complete the owning product’s explicit decision. |
| Restore needs service start | The snapshot was restored but services have not resumed. | Use Start, then Check and verify a saved record; do not blindly repeat restore. |

## Verified workflows and limits

### Earlier release: Windows 1.6.0.1 Beta 1

The table lists selected synthetic workflows recorded in the original [Windows 1.6.0.1 Beta 1](https://github.com/townlight/townlight/releases/tag/townlight-beta-1) Sandbox run. Station’s later delivery had [separate Windows 1.6.0.1 acceptance](https://github.com/townlight/townlight/releases/tag/townlight-beta-1-station-delivery). The [Windows 1.8.0.1 acceptance summary](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.8.0.1/ACCEPTANCE-Windows-1.8.0.1.md) recorded the workflows and upgrade path exercised on the previous 1.8.0.1 MSI.

| Product | Recorded result | Precisely exercised |
|----|----|----|
| Records | PASS | Intake, note, original attachment/readback, separate release copy, explicit release decision, draft/approval, approved response and release package exports, fulfillment/readback and native workspace. |

The Windows 1.8.0.1 acceptance covered the tested installation paths and selected synthetic workflows, including Boards & Commissions, Contracts, and Procurement. Earlier results applied to their original builds. City field acceptance, physical equipment and network commissioning, Station automatic provisioning, and comprehensive UI and role coverage were outside the 1.8.0.1 checks.

## Terms of service and license

### Scope and status

These terms describe the Townlight Beta 1 software and this documentation package. This public Windows beta is for evaluation. No uptime commitment, support response time, indemnity, data-processing agreement or paid service is created by these documents. A separate signed agreement, if any, governs services it actually provides.

### Software license and rights

Current Townlight-owned distributions identified in this release use **Apache-2.0** for code and **CC BY 4.0** for documents. The full license is supplied with this documentation and with the source companion. The license governs rights to run, copy, modify and convey the covered software; these operational terms do not add restrictions to those rights. Historical grants and dependency licenses retain their own terms. CivicCast remains a separate product and is not relicensed by this documentation work.

When conveying covered software, retain applicable notices and provide the corresponding source and installation/build information required by the license. For a modified version you redistribute, include a copy of the License and retain the required notices, as section 4 of the Apache License, Version 2.0 describes. The companion archive identifies the source for this release; a link to a different public branch is not a substitute for the matching source. Read the supplied license for the complete conditions. See the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).

### Data ownership and access

Importing a document does not transfer its ownership or grant permission to publish it. The operating organization controls its accounts, access decisions, lawful source use, retention and review/release policy. Keep resident information, credentials, private notes and restricted evidence in their authorized locations. Documentation examples contain fictional data. No real city account, credential or record is required to exercise these examples in an isolated test environment.

### Local operation and external processors

The accepted beta workflow is local and uses named staff accounts. Station has separate storage and credentials. Configure backup destinations and optional model/network providers deliberately. A configured external provider may receive submitted prompts, images or audio according to that configuration and provider’s terms; this documentation does not promise that every optional configuration is offline. An email outbox or local public view does not establish external delivery or an internet deployment. This static documentation site has no analytics, account collection or remote font dependency.

### Staff decisions and source applicability

Staff verify the jurisdiction, source currency, permissions, citations and proposed audience. Model output and generated guidance require review. No draft is automatically an official legal interpretation, zoning determination, permit approval, fee assessment, enforcement notice or records-release decision. Official permit fee authority remains with the adopted source and responsible organization; imported amounts do not become a new authoritative calculation.

### Beta operation and recovery

For an existing city, make and verify a backup, close Townlight, run the signed Windows 1.13.0.3 MSI, then reopen Townlight under the same Windows account and existing profile. Townlight for Windows 1.13.0.3 was tested on the exact signed installer: a fresh installation and an upgrade from 1.13.0.2 passed in strict mode, and uninstall kept every city data file unchanged. These tests use synthetic data and a test portal, not real city data. See the [acceptance record](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.3/ACCEPTANCE-Windows-1.13.0.3.md).

### Warranty and liability

The covered software’s warranty and liability conditions are those in sections 7–8 of the supplied Apache License 2.0 and any applicable separate written undertaking. This documentation creates no additional warranty or limitation beyond those terms. Third-party software is subject to its retained license notices. Nothing here removes rights that applicable law makes nonwaivable.

### Support and incident reporting

Use the project’s existing SUPPORT and SECURITY guidance for its matching repository. Report reproducible behavior with the version, operation and redacted logs. Do not put credentials, resident records or unredacted evidence in a public issue. Coordinate sensitive reports through the channel designated in SECURITY. No new support address or service commitment is invented here.

### Ending a beta exercise and document changes

When an organization ends testing, it controls retention/export and removes access according to its policy. Uninstall may retain data; back up and inspect the selected removal options. Ending an exercise does not revoke rights already granted by the applicable license. Later software/documentation versions must identify their changed release and scope; historical receipts retain their original identities. These terms do not claim that a city has accepted a contract merely by reading a manual.

## Glossary

| Term | Meaning |
|----|----|
| Approval | An explicit authorized decision on the saved text/artifact. It is separate from saving or attachment. |
| Canonical record | The owning product’s retained identity and saved version, rather than an editable copied label. |
| Composition | The selected set of desktop modules; the profile labeled Townlight Inspections candidate (it installs all 23 modules) is the profile Windows 1.13.0.3 installs. |
| Corresponding source | The source/build material matching the delivered covered program, subject to its license. |
| Derivative / Records copy | A separately prepared document with its own intended audience and hash. |
| Hash / SHA256 | A fingerprint of exact bytes. It detects change; it does not establish legal authority. |
| Idempotency | Repeating the same identified request has the same intended effect; changing its payload can be refused. |
| IPC | The native desktop command boundary between its browser interface and Rust host. |
| MCP | Model Context Protocol; no direct Townlight product server is enabled by this beta. |
| Original | Retained source bytes. A reviewed derivative does not replace them. |
| Provenance | Source, version, date, actor and relationship information retained with evidence. |
| Revision | An immutable saved version. Later edits do not inherit an earlier review automatically. |
| Snapshot | A fixed audience-specific copy tied to a source/reviewed revision. |
| Station | Townlight’s separate media boundary using a pinned CivicCast-derived engine; standalone CivicCast remains separate. |

## Alphabetical subject index

- **Accounts and authentication** — [Security and permissions](https://townlight.github.io/manuals/records.html#security-and-permissions).
- **License and source** — [Terms of service and license](https://townlight.github.io/manuals/records.html#terms-of-service-and-license).
- **API contracts** — [API and integration examples](https://townlight.github.io/manuals/records.html#api-and-integration-examples).
- **Architecture** — [Architecture](https://townlight.github.io/manuals/records.html#architecture).
- **Backup** — [Backup recovery and maintenance](https://townlight.github.io/manuals/records.html#backup-recovery-and-maintenance).
- **Beta version** — [Beta identity](https://townlight.github.io/manuals/records.html#beta-identity).
- **Configuration** — [Configuration and administration](https://townlight.github.io/manuals/records.html#configuration-and-administration).
- **Evidence and acceptance** — [Verified workflows and limits](https://townlight.github.io/manuals/records.html#verified-workflows-and-limits).
- **Fees and official decisions** — [Terms of service and license](https://townlight.github.io/manuals/records.html#terms-of-service-and-license).
- **First run** — [First run](https://townlight.github.io/manuals/records.html#first-run).
- **Handoffs and audience** — [Connected workflows](https://townlight.github.io/manuals/records.html#connected-workflows).
- **MCP** — [MCP and automation boundary](https://townlight.github.io/manuals/records.html#mcp-and-automation-boundary).
- **Originals and provenance** — [Security and permissions](https://townlight.github.io/manuals/records.html#security-and-permissions).
- **Recovery** — [Backup recovery and maintenance](https://townlight.github.io/manuals/records.html#backup-recovery-and-maintenance).
- **Staff procedures** — [Daily workflow](https://townlight.github.io/manuals/records.html#daily-workflow).
- **Station configuration** — [Configuration and administration](https://townlight.github.io/manuals/records.html#configuration-and-administration).
- **Technical stack** — [Technical specifications](https://townlight.github.io/manuals/records.html#technical-specifications).
- **Troubleshooting** — [Troubleshooting](https://townlight.github.io/manuals/records.html#troubleshooting).

### Operating subject links

- **Request pile** — [Daily workflow](https://townlight.github.io/manuals/records.html#daily-workflow).
- **Configure templates and inspect the outbox** — [Configure templates and inspect the outbox](https://townlight.github.io/manuals/records.html#configure-templates-and-inspect-the-outbox).
- **Exercise existing local public intake and tracking** — [Exercise existing local public intake and tracking](https://townlight.github.io/manuals/records.html#exercise-existing-local-public-intake-and-tracking).
- **Fees messages notifications and local intake** — [Fees messages notifications and local intake](https://townlight.github.io/manuals/records.html#fees-messages-notifications-and-local-intake).
- **Record a fee line or waiver** — [Record a fee line or waiver](https://townlight.github.io/manuals/records.html#record-a-fee-line-or-waiver).
- **Save staff and requester messages** — [Save staff and requester messages](https://townlight.github.io/manuals/records.html#save-staff-and-requester-messages).

## Source and document control

This edition is authored from the immutable corresponding-source companion, the generated installed-domain schema and the retained workflow receipts. The current software versions and signed artifacts are unchanged.

### Workflow subject index

- **Draft and approve** — [Daily workflow, step 5](https://townlight.github.io/manuals/records.html#workflow-5).

- **Export both artifacts** — [Daily workflow, step 6](https://townlight.github.io/manuals/records.html#workflow-6).

- **Find responsive evidence** — [Daily workflow, step 2](https://townlight.github.io/manuals/records.html#workflow-2).

- **Fulfill and retain** — [Daily workflow, step 7](https://townlight.github.io/manuals/records.html#workflow-7).

- **Preserve the original** — [Daily workflow, step 3](https://townlight.github.io/manuals/records.html#workflow-3).

- **Receive and identify the request** — [Daily workflow, step 1](https://townlight.github.io/manuals/records.html#workflow-1).

- **Record each release decision** — [Daily workflow, step 4](https://townlight.github.io/manuals/records.html#workflow-4).

- [Source inventory and file hashes](https://townlight.github.io/reference/source-inventory.json)

- [All component metadata](https://townlight.github.io/reference/component-metadata.json)

- [Installed domain OpenAPI](https://townlight.github.io/reference/desktop-domain-openapi.json)

- [Workflow matrix](https://townlight.github.io/reference/workflow-matrix.json)

- [Full Apache-2.0 license text](https://www.apache.org/licenses/LICENSE-2.0)

<div class="section" aria-label="Resident portal">

The resident portal is deployed separately. See the [Townlight Portal Guide](https://townlight.github.io/manuals/portal.html) for its workflow and acceptance limits.

</div>

## Earlier release: Windows 1.11.0.1 department integration

On the Windows 1.11.0.1 beta, approved Library programs and Elections information publish through Communications with a Records archive for each revision. Records roles govern archive access. Utilities public replies appear in 311 request history. Hosted fresh testing verified all three workflows.

[Signed beta release](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.11.0.1) · [Acceptance record](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.11.0.1/ACCEPTANCE-Windows-1.11.0.1.md) · [Department workflow guide](https://github.com/townlight/townlight/blob/main/docs/windows-utilities-library-elections.md)
