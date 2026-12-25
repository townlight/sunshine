# Public Disclosure: Use of Artificial Intelligence in Records Management

**{{CITY_NAME}}, {{STATE}}**
**Effective Date: {{EFFECTIVE_DATE}}**

---

> **Drafting note. Delete this note before you publish.**
>
> - The features depend on the version your city runs. Delete each line about a feature your city does not have or does not use. For example, the Records screen of the Townlight Windows app has no AI search, no AI summary and no exemption scan. It does have a "Generate Local AI Draft" button on the city's main computer.
> - Townlight Records has no setting that turns AI off for one request. The Records web server has no single setting that turns all AI off. In the Windows app, the city can choose "Continue without local AI" during setup. This is not a lock: local AI can still be set up later.
> - On the Records web server, search always uses a local AI model to compare meanings, and "Generate" for a response letter always tries the local AI model first. The AI summary of search results runs only when staff tick the box for it. The exemption scan, its extra AI pass and the review of each flag work only through the API; the web pages have no buttons for them. The web server also uses a local AI model on each document when it is added, to make it searchable by meaning.
> - If your version has the request pile, the local AI that looks for repeat requests is off until a Townlight administrator turns it on. That switch is for the whole city, not for one request.
> - Ask your IT staff to confirm that the model address (`OLLAMA_BASE_URL`) is a computer that {{CITY_NAME}} controls.

## 1. System Description

{{CITY_NAME}} utilizes Townlight Records, an open-source records management assistance tool, to support staff in processing public records requests submitted under applicable open records laws. Townlight Records runs on hardware owned and operated by {{CITY_NAME}}. Its AI models run on that hardware too. Request text and documents are not sent to an outside AI company.

<a id="what-civicsunshine-does"></a>

### What Townlight Records Does

- **Document search and retrieval:** Assists staff in locating responsive documents across municipal repositories by comparing the words and the meaning of a search with indexed records. If staff ask for it, it also writes a short summary of the results.
- **Reading scanned documents:** Uses a local AI model to turn scanned pages and images into text that can be searched.
- **Exemption identification:** Flags text that may be subject to an exemption (e.g., personally identifiable information, attorney-client privilege, law enforcement sensitive data). Pattern rules do this. Staff can also ask for an extra pass by the local AI model.
- **Response drafting:** Generates a draft response letter from the request, the requester's name and the list of attached documents. In the Windows app, the draft also uses the deadline, the fee estimate, the messages about the request, and the notes, sources and exemption decisions that staff recorded. Staff review and edit every draft before release.
- **Repeat requests (only if the request pile is installed and an administrator turned on its local AI):** Suggests which requests ask for the same records. Staff confirm or dismiss each suggestion.

Townlight Records also estimates fees. This is simple arithmetic on the quantities, prices or amounts that staff enter. It does not use AI.

<a id="what-civicsunshine-does-not-do"></a>

### What Townlight Records Does NOT Do

- **Townlight Records does not make final decisions.** The AI only makes suggestions and drafts. {{CITY_NAME}} staff decide on exemptions, redactions, response language and fees.
- **Townlight Records does not deny or grant requests.** All decisions to fulfill, partially fulfill, or deny a records request are made by authorized {{CITY_NAME}} staff.
- **Townlight Records does not redact documents.** Staff make every redaction themselves.
- **The AI does not write to requesters.** Response letters are reviewed, edited as necessary, and sent by {{CITY_NAME}} personnel. If {{CITY_NAME}} sets up outgoing email, Townlight Records can send standard status notices, such as "request received". These use fixed text and no AI.
- **The AI models do not learn from requests.** Townlight Records stores requests and contact details as records, but does not use them to update its models.

## 2. Human Oversight Guarantees

{{CITY_NAME}} maintains the following human oversight requirements for all AI-assisted records processing:

| Decision Point | AI Role | Human Role |
|---|---|---|
| Exemption determination | Flags text that may be exempt, with a category | Staff reviews each suggestion and accepts or rejects it |
| Document redaction | None | Staff makes every redaction |
| Response letter content | Drafts response language | Staff reviews and edits all language before release |
| Request denial | Not involved in denial decisions | Authorized staff or city attorney makes all denial decisions |
| Fee calculation | None (arithmetic on amounts that staff enter) | Staff reviews and approves final fee amounts |
| Appeal handling | None | Staff and/or city attorney handle all appeals |

It is {{CITY_NAME}}'s policy that a qualified staff member reviews the complete response and approves it before it is sent. Townlight Records does not send response letters by itself.

## 3. Data Sovereignty

{{CITY_NAME}} keeps control of the data that Townlight Records processes:

- The system runs on hardware owned and maintained by {{CITY_NAME}}.
- All AI models run on {{CITY_NAME}}'s hardware. Documents and request text are not sent to an outside AI service.
- The Townlight Records server connects to an outside service only if {{CITY_NAME}} sets it up, for example an email server or a Microsoft 365 or SharePoint source. AI model files are downloaded from the internet; no request or document is sent for that.
- The web pages of the Records web server load fonts from Google, so each user's browser connects to Google. The font request does not contain request or document text.
- {{CITY_NAME}} retains full ownership of all data, models, and outputs.
- The system includes no telemetry, analytics, or usage reporting that transmits data externally.

## 4. Software Transparency

Townlight Records is open-source software licensed under the Apache License, Version 2.0. The source code is publicly available for inspection, audit, and independent review. {{CITY_NAME}} welcomes public scrutiny of the tools used in records management.

## 5. Contact Information

For questions about {{CITY_NAME}}'s use of AI in records management, contact:

**{{CONTACT_NAME}}**
{{CONTACT_TITLE}}
{{CITY_NAME}}, {{STATE}}
Email: {{CONTACT_EMAIL}}
Phone: {{CONTACT_PHONE}}

[OPTIONAL. Keep this sentence only if {{CITY_NAME}} staff will handle such a request by hand. If not, delete it. Delete this note before you publish.]

Any requester may ask that {{CITY_NAME}} staff process their records request by hand, without the AI features of Townlight Records. Processing may take longer.

---

> **Disclaimer:** Consult your city attorney before adoption. This disclosure template is a starting point and should be adapted to your jurisdiction's specific legal requirements, policies, and operational context.

Template provided by Townlight Records (Apache-2.0).
