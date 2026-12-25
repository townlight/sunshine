# Colorado AI Act (SB 24-205) Impact Assessment

<a id="civicsunshine--deployer-assessment"></a>

## Townlight Records — Deployer Assessment

**Deploying Entity:** {{CITY_NAME}}, {{STATE}}
**Assessment Date:** {{EFFECTIVE_DATE}}
**Prepared By:** {{CONTACT_NAME}}
**System Name:** Townlight Records
**System Version:** {{SYSTEM_VERSION}}

---

> **Drafting note. Delete this note before you sign.** The features depend on the version your city runs. Delete each line about a feature your city does not have or does not use. Townlight Records has no setting that turns AI off for one request. Check each statement against your own installation.

## 1. System Classification

### 1.1 Risk Determination

**Classification: NOT a High-Risk Artificial Intelligence System**

Under the Colorado AI Act (SB 24-205), a "high-risk artificial intelligence system" is one that makes, or is a substantial factor in making, a "consequential decision." Consequential decisions include those affecting education, employment, financial services, government services, healthcare, housing, insurance, and legal services.

### 1.2 Rationale for Non-High-Risk Classification

Townlight Records is classified as **not high-risk** for the following reasons:

1. **No autonomous decision-making:** Townlight Records does not make, and is not a substantial factor in making, any consequential decision. The system provides suggestions and draft content. {{CITY_NAME}} requires authorized staff to review and approve them before any action is taken.

2. **Advisory role only:** The system functions as a staff productivity tool that assists with document search, reading scanned pages, exemption identification, response drafting and, only if the request pile is installed and an administrator turned on its local AI, finding repeat requests. It does not determine whether a records request is granted, denied, or partially fulfilled.

3. **No direct impact on individuals:** The system does not evaluate, score, classify, or make determinations about individual requesters. It processes documents and request text. The model that drafts a letter also receives the requester's name.

4. **Human review:** {{CITY_NAME}} requires staff to review every output of the system before it affects the outcome of a records request. Staff can accept or reject any exemption flag and can change any draft.

5. **No consequential government services determination:** Processing efficiency for records requests does not constitute a consequential decision regarding access to government services. The legal right to records is determined by statute, and the AI does not alter that right.

### 1.3 Voluntary Compliance

Despite the non-high-risk classification, {{CITY_NAME}} voluntarily adopts the following practices consistent with the spirit of the Colorado AI Act to demonstrate responsible AI governance.

## 2. Human Review

The following table documents every decision point where Townlight Records produces output that could influence records request processing, and the corresponding human oversight requirement:

| Decision Point | AI Role | Human Role | Override Available? |
|---|---|---|---|
| Document search and retrieval | Ranks and surfaces potentially responsive documents; summarizes results if staff ask | Staff reviews result set; may add or remove documents | Yes — staff can search the source files outside Townlight Records |
| Reading scanned documents | Turns scanned pages and images into searchable text | Staff reads the original document before relying on the text | Yes — staff can read the original |
| Repeat requests (only if the request pile is installed and an administrator turned on its local AI) | Suggests which requests ask for the same records | Staff confirms or dismisses each suggestion | Yes — an administrator can turn this AI off for the whole city |
| Exemption identification | Flags text that may be exempt, with a category (pattern rules, plus an AI pass if staff ask for it) | Staff evaluates each suggestion against the actual document and statute | Yes — staff can reject all suggestions |
| Redaction | Not involved | Staff makes every redaction | N/A — AI is excluded |
| Response letter drafting | Generates draft response text from the request, the requester's name and the list of attached documents (in the Windows app, also from the deadline, the fee estimate, messages, staff notes and exemption decisions) | Staff reviews, edits, and approves all language before sending | Yes — staff can replace the whole draft with their own text |
| Fee calculation | Not involved (arithmetic on amounts that staff enter) | Staff reviews and approves final fee amounts | N/A — no AI is used |
| Request denial | Not involved | Authorized staff or city attorney makes all denial decisions | N/A — AI is excluded |
| Appeal processing | Not involved | Staff and/or city attorney handle all appeal determinations | N/A — AI is excluded |

**How review works:** Exemption flags wait for a staff member to accept or reject them. Response letters are saved as drafts, and Townlight Records does not send them. On the Records web server, only a reviewer or administrator can approve a letter, but the software does not check that every flag was reviewed, or that the letter was approved, before it is marked as sent. On the web server, a letter stays marked as approved even if staff change its text afterwards. In the Windows app, "Export Response" and "Mark Fulfilled" work only after staff approve the exact text, and any later change to the text cancels the approval. "Build Release Package" does not need approval, and its file contains the current draft. Staff must not send that file to a requester before the response is approved. {{CITY_NAME}} makes the checks that the software does not make part of its own procedure.

## 3. Data Governance

### 3.1 Data Sources

| Data Category | Source | Contains PII? | Retention |
|---|---|---|---|
| Municipal documents | {{CITY_NAME}} document repositories | Potentially | Per {{CITY_NAME}} retention schedule |
| Records requests | Requester submissions | Yes (contact info) | Per {{CITY_NAME}} retention schedule |
| AI model weights | Pre-trained open-source models | No | Indefinite (static, not updated from data) |
| System logs | Application audit trail | Yes (staff IDs, requester names, search words, request text, letter text and network addresses) | Per {{CITY_NAME}} retention schedule |

### 3.2 Data Residency

- All data is stored and processed on hardware owned by {{CITY_NAME}}, located at {{CITY_NAME}} facilities.
- The Townlight Records server connects to an outside service only if {{CITY_NAME}} sets it up, for example an email server or a Microsoft 365 or SharePoint source. [List each one here, or write "none".]
- The web pages of the Records web server load fonts from Google, so each user's browser connects to Google. The font request does not contain request or document text.
- AI models run on {{CITY_NAME}}'s hardware; documents and request text are not sent to an outside AI service. The model files are downloaded from the internet.
- No telemetry or usage analytics are transmitted externally.

### 3.3 Data Subject Rights

- Townlight Records cannot turn AI off for one request.
- [OPTIONAL. Keep this sentence only if {{CITY_NAME}} staff will handle such a request by hand. If not, delete it. Delete this note before you sign.] Requesters may ask that {{CITY_NAME}} staff process their request by hand, without the AI features of Townlight Records.
- {{CITY_NAME}}'s existing records retention and destruction policies apply to all data in the system.
- No personal data is used to train, fine-tune, or update AI models.

## 4. Risk Mitigation

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| AI suggests incorrect exemption | Medium | Medium | Mandatory staff review of every exemption suggestion; audit logging of overrides |
| AI misses responsive document | Low | Medium | Staff can also search the source files by hand |
| AI flags too much text as exempt | Medium | Low | Staff reviews every flag and can reject it; staff makes every redaction |
| AI does not flag exempt text | Medium | High | Staff reads every document before release; training on common exemption patterns |
| AI groups two different requests (only if the local AI of the request pile is on) | Medium | Medium | Staff reads each group and confirms or dismisses it |
| Bias in document ranking | Low | Low | Ranking compares the search with document text; staff reviews the results |
| Data breach via AI system | Low | High | AI runs on {{CITY_NAME}}'s hardware; standard IT security controls apply, including to any outside service the city connects |
| Staff over-reliance on AI | Medium | Medium | Training requirements; periodic checks by hand |

## 5. Ongoing Monitoring Requirements

{{CITY_NAME}} commits to the following ongoing monitoring practices:

### 5.1 Regular Review

- **Quarterly review** of AI suggestion acceptance/rejection rates to detect potential over-reliance.
- **Annual review** of this impact assessment and update as system capabilities or legal requirements change.
- **Incident review** within 30 days of any identified AI error that materially affected a records request outcome.

### 5.2 Staff Training

- All staff using Townlight Records must complete initial training on the system's capabilities and limitations.
- Annual refresher training on AI oversight responsibilities.
- Training records maintained by {{CONTACT_NAME}}.

### 5.3 Public Transparency

- {{CITY_NAME}} publishes an AI Use Disclosure (see companion template) describing the system and human oversight guarantees.
- Response letters include AI disclosure when AI-assisted features are used (see Response Letter Disclosure template).
- This impact assessment is available to the public upon request.

### 5.4 Audit Trail

- Townlight Records keeps an audit log of searches, exemption scans, staff decisions on exemption flags, response letter drafts and changes, and request status changes. The log records that a scan or draft was made; the flags and drafts are stored with the request. On the Records web server, exporting search results to a CSV file (the "Export CSV" button on the Search page) is not logged.
- The Records web server deletes audit entries after a set number of days (`AUDIT_RETENTION_DAYS`, 1,095 unless changed). It first saves an archive file, but that file does not include the details of each entry. {{CITY_NAME}} sets this number to match its records retention schedule.
- Logs are available for internal audit, legal review, or public records requests as applicable.

## 6. Certification

I certify that this impact assessment accurately describes {{CITY_NAME}}'s deployment and use of Townlight Records as of the assessment date.

**Name:** {{CONTACT_NAME}}
**Title:** {{CONTACT_TITLE}}
**Date:** {{EFFECTIVE_DATE}}

**Signature:** ___________________________

---

> **Disclaimer:** Consult your city attorney before adoption. This impact assessment template is a starting point. While Townlight Records is designed to fall outside the Colorado AI Act's high-risk classification, your jurisdiction should independently evaluate its obligations under applicable law.

Template provided by Townlight Records (Apache-2.0).
