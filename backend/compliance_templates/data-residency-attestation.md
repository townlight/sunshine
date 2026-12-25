# Data Residency Attestation

**{{CITY_NAME}}, {{STATE}}**
**Date: {{EFFECTIVE_DATE}}**

---

> **Drafting note. Delete this note before you sign.** Townlight Records can be connected to outside services, such as an email server, Microsoft 365 mail or SharePoint. Section 1.2 must list each one your city uses. Do not sign a statement that is not true for your installation.

<a id="attestation-of-local-data-residency-for-civicsunshine"></a>

## Attestation of Local Data Residency for Townlight Records

I, {{CONTACT_NAME}}, {{CONTACT_TITLE}} of {{CITY_NAME}}, {{STATE}}, hereby attest to the following facts regarding the deployment and operation of Townlight Records within {{CITY_NAME}}'s infrastructure.

## 1. Attestation Statements

### 1.1 Local Deployment

Townlight Records is installed and operates exclusively on server hardware owned by {{CITY_NAME}} and physically located at:

**{{FACILITY_ADDRESS}}**

The system is administered by {{CITY_NAME}} IT staff. No third party has physical or remote administrative access to the server unless explicitly authorized by {{CONTACT_NAME}} for a documented maintenance purpose.

### 1.2 Cloud Services

Townlight Records does not need a cloud service to run. {{CITY_NAME}} has connected it to these outside services: [list each one, for example an email server, Microsoft 365 mail, SharePoint or another data source, or write "none"].

Townlight Records does not use:

- A cloud-hosted database or cloud storage for its own data (e.g., AWS S3, Azure Blob, Google Cloud Storage)
- Cloud-hosted AI/ML inference APIs (e.g., OpenAI API, Azure AI, Google Vertex AI, AWS Bedrock)
- Cloud-hosted application platforms (e.g., Heroku, Vercel, Azure App Service)
- Cloud-hosted search or analytics services

All application components — the web server, database, AI models, document storage, and search indices — run on locally hosted infrastructure described in Section 3 below. There are two exceptions, and both load only page files, not city data: the fonts of the web pages (see Section 1.3), and the technical API help pages (`/docs` and `/redoc`), which load scripts from a public content network.

### 1.3 No Telemetry

Townlight Records does not send usage data to its makers or to any other company. Specifically:

- No usage analytics or telemetry data is collected or transmitted.
- No crash reports or error logs are sent to external services.
- No document content or request data is sent outside {{CITY_NAME}}'s network, except to the services listed in Section 1.2. If outgoing email is set up, status notices with the requester's name and request number go through that email server.
- The application does not phone home, check for updates externally, or communicate with any Townlight Records project infrastructure.

The web pages of the Records web server load fonts from Google, so each user's browser connects to Google. The font request does not contain request or document text.

### 1.4 Local AI Models

All artificial intelligence and machine learning models used by Townlight Records operate locally:

- Model weights are stored on {{CITY_NAME}}'s servers.
- All inference (AI processing) occurs on {{CITY_NAME}}'s hardware.
- No data is sent to external APIs for AI processing.
- Models are not updated, fine-tuned, or retrained using external services.
- Model files are downloaded from the internet, during setup or when an administrator turns on a feature that needs a model. No request or document is sent for that. After the download, the models run on {{CITY_NAME}}'s hardware.

### 1.5 Verification

{{CITY_NAME}} has verified the above attestation statements through the following methods:

- **Network audit:** Reviewed firewall logs and network traffic to confirm that the Townlight Records server sends data only to the services listed in Section 1.2. Date of last audit: {{LAST_AUDIT_DATE}}
- **Source code review:** Confirmed that the deployed version of Townlight Records contains no telemetry code and no calls to an outside AI service.
- **Configuration review:** Verified that the application configuration and data sources name only the services listed in Section 1.2, and that the AI model address (`OLLAMA_BASE_URL`) is a computer that {{CITY_NAME}} controls.
- **Physical inspection:** Confirmed server hardware is located at the attested facility address and is physically secured.

## 2. Data Categories and Storage Locations

| Data Category | Storage Location | Encryption | Access Control |
|---|---|---|---|
| Municipal documents | Local file system / local database | {{ENCRYPTION_AT_REST}} | Role-based; staff credentials |
| Records request data | Local PostgreSQL database | {{ENCRYPTION_AT_REST}} | Role-based; staff credentials |
| Requester contact info | Local PostgreSQL database | {{ENCRYPTION_AT_REST}} | Role-based; staff credentials |
| AI model weights | Local file system | N/A (non-sensitive) | OS-level file permissions |
| Application logs | Local file system | {{ENCRYPTION_AT_REST}} | IT administrator access |
| Audit trail | Local PostgreSQL database. On the Records web server, entries older than the set number of days are moved to archive files on the local file system. | {{ENCRYPTION_AT_REST}} | Full log: administrators only. Staff can see the change history of exemption rules and, in the Windows app, may see short entries about requests. Archive files: IT administrator access. |
| Backups | {{BACKUP_LOCATION}} | {{BACKUP_ENCRYPTION}} | IT administrator access |

## 3. Hardware Specifications

The following hardware is used to host Townlight Records:

| Component | Specification |
|---|---|
| Server Location | {{FACILITY_ADDRESS}} |
| Operating System | {{SERVER_OS}} |
| Processor | {{SERVER_CPU}} |
| Memory (RAM) | {{SERVER_RAM}} |
| Storage | {{SERVER_STORAGE}} |
| Network | {{NETWORK_CONFIG}} |
| UPS / Power Backup | {{POWER_BACKUP}} |

### Physical Security

- Server is located in: {{SERVER_ROOM_DESCRIPTION}}
- Physical access is restricted to: {{PHYSICAL_ACCESS_LIST}}
- Environmental controls: {{ENVIRONMENTAL_CONTROLS}}

## 4. Signature Block

I attest that the information provided in this document is true and accurate to the best of my knowledge as of the date signed.

**Primary Attestor:**

Name: {{CONTACT_NAME}}
Title: {{CONTACT_TITLE}}
Department: {{DEPARTMENT}}
Date: {{EFFECTIVE_DATE}}

Signature: ___________________________

---

**Reviewing Authority:**

Name: {{REVIEWER_NAME}}
Title: {{REVIEWER_TITLE}}
Date: _______________

Signature: ___________________________

---

**City Attorney Acknowledgment (Optional):**

Name: {{ATTORNEY_NAME}}
Title: City Attorney, {{CITY_NAME}}
Date: _______________

Signature: ___________________________

---

> **Disclaimer:** Consult your city attorney before adoption. This attestation template is a starting point. Your jurisdiction may have additional data residency, security, or compliance requirements that should be incorporated.

Template provided by Townlight Records (Apache-2.0).
