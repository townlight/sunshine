# Microsoft 365 connectors — administrator guide

Townlight Records can ingest files from SharePoint Online document libraries
(`sharepoint`) and messages from Microsoft 365 mailboxes (`m365_mail`). Both
connectors use Microsoft Graph with **app-only** (client credentials)
authentication. No user sign-in is required, and no interactive browser window
is opened.

This guide is for a town's Microsoft 365 / Entra ID administrator. All values
below are examples; use your own tenant ID, client ID and site/mailbox names.

> **Why not IMAP?** Exchange Online has removed Basic authentication for IMAP
> and POP. A mailbox password cannot reach Microsoft 365. The `m365_mail`
> connector uses Graph `Mail.Read` (application) with Exchange RBAC for
> Applications instead.

## 1. Register an application in Entra ID

1. Sign in to the [Microsoft Entra admin center](https://entra.microsoft.com)
   as an administrator.
2. Go to **Identity → Applications → App registrations → New registration**.
3. Name the app (for example, `Townlight Records Connector`).
4. Supported account types: **Accounts in this organizational directory only
   (single tenant)**.
5. Leave **Redirect URI** empty (app-only flow has no redirect).
6. Select **Register**.
7. Record the **Application (client) ID** and **Directory (tenant) ID**. You will
   enter both in Townlight Records.

## 2. Grant Microsoft Graph application permissions

1. In the app registration, open **API permissions → Add a permission →
   Microsoft Graph → Application permissions**.
2. Add:
   - `Sites.Selected` — for the SharePoint connector. An administrator grants
     the app access to each chosen site individually (step 4).
   - `Mail.Read` — for the Microsoft 365 mail connector. The mailbox scope is
     limited in step 5.
3. Select **Grant admin consent for <tenant>** and confirm the consent dialog.
4. Verify both permissions show **Granted** status.

`Sites.Selected` does not allow the app to call `/search/query`. The connector
does not use search; it resolves each configured site URL directly and walks
the library delta feed.

## 3. Create a client secret

1. In the app registration, open **Certificates & secrets → Client secrets →
   New client secret**.
2. Add a description and choose an expiry that matches your rotation policy.
3. Select **Add**, then immediately copy the secret **Value** (not the Secret
   ID). The value is shown only once.
4. Store the secret in a password manager or protected configuration. You will
   paste it into the Townlight Records data source form. Townlight stores the
   data source configuration encrypted at rest and never writes the secret to
   logs or error messages.
5. Plan to rotate the secret before it expires, then update the data source in
   Townlight Records.

## 4. Grant the app access to each SharePoint site

`Sites.Selected` requires an explicit per-site grant with the **read** role.
Choose one of the following methods.

### Option A — Microsoft Graph (site permissions API)

Get the site ID first:

```http
GET https://graph.microsoft.com/v1.0/sites/{hostname}:/{server-relative-path}
```

For example, `GET https://graph.microsoft.com/v1.0/sites/contoso.sharepoint.com:/sites/records`.
Then grant the app read access using the site ID and the app's **Application
(client) ID**:

```http
POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions
Content-Type: application/json

{
  "roles": ["read"],
  "grantedToIdentities": [
    {
      "application": {
        "id": "<application-client-id>",
        "displayName": "Townlight Records Connector"
      }
    }
  ]
}
```

### Option B — PnP PowerShell

```powershell
Connect-PnPOnline -Url "https://contoso.sharepoint.com/sites/records" -Interactive
Grant-PnPAzureADAppSitePermission `
  -AppId "<application-client-id>" `
  -DisplayName "Townlight Records Connector" `
  -Permissions Read `
  -Site "https://contoso.sharepoint.com/sites/records"
```

Repeat for each site URL you plan to configure in Townlight Records. The app
can read files in document libraries on granted sites only.

## 5. Limit mailboxes with Exchange RBAC for Applications

`Mail.Read` (application) is tenant-wide unless you scope it. Use Exchange
Online PowerShell to create a service principal for the app and assign the
`Application Mail.Read` management role against a mail-enabled scope (a
recipient filter or an administrative unit). The app can then read only the
mailboxes in that scope.

1. Find the app's **service principal object ID** (not the client ID):

   ```powershell
   Connect-MgGraph -Scopes "Application.Read.All"
   Get-MgServicePrincipal -Filter "appId eq '<application-client-id>'" |
     Select-Object Id, DisplayName, AppId
   ```

2. Connect to Exchange Online PowerShell:

   ```powershell
   Connect-ExchangeOnline
   ```

3. Register the service principal and restrict it to chosen mailboxes. This
   example uses a mail-enabled security group or distribution list named
   `Townlight Records Mailboxes` (or replace the filter with the specific
   mailbox addresses/group you want the app to read):

   ```powershell
   New-ServicePrincipal `
     -AppId "<application-client-id>" `
     -ObjectId "<service-principal-object-id>" `
     -DisplayName "Townlight Records Connector"

   New-ManagementScope `
     -Name "TownlightRecordsMailboxes" `
     -RecipientRestrictionFilter "Name -eq 'Townlight Records Mailboxes'"
   # Alternatively scope by administrative unit:
   # New-ManagementScope -Name "TownlightRecordsMailboxes" `
   #   -RecipientAdministrativeUnitScope "<administrative-unit-object-id>"

   New-ManagementRoleAssignment `
     -App "<service-principal-object-id>" `
     -Role "Application Mail.Read" `
     -CustomResourceScope "TownlightRecordsMailboxes"
   ```

4. Confirm the assignment:

   ```powershell
   Get-ManagementRoleAssignment -RoleAssignee "<service-principal-object-id>"
   ```

If a mailbox is outside the scope, Graph returns `403 ErrorAccessDenied` for
that mailbox. `New-ServicePrincipal` may fail if the service principal already
exists; in that case reuse the existing one.

## 6. Configure the connector in Townlight Records

1. Sign in to Townlight Records as an administrator.
2. Open **Data Sources → Add Source**.
3. Step 1: enter a **Source Name** and select **SharePoint** or **Microsoft 365
   Mail** as the source type.
4. Step 2: fill in the connection fields:

   **Both connectors**
   - **Tenant ID** — Directory (tenant) ID from step 1, or your tenant domain
     (for example, `contoso.onmicrosoft.com`).
   - **Client ID** — Application (client) ID from step 1.
   - **Client Secret** — secret **Value** from step 3. The field is masked.

   **SharePoint**
   - **SharePoint Site URLs** — one site URL per line or comma-separated (for
     example, `https://contoso.sharepoint.com/sites/records`). Each site must
     have the grant from step 4.
   - **Library Names** (optional) — comma-separated document library names.
     Leave blank to ingest every document library on each site.
   - **Folder Path** (optional) — only ingest files under this folder, relative
     to the library root (for example, `Public Records/Permits`).

   **Microsoft 365 Mail**
   - **Mailbox Addresses** — one mailbox address per line or comma-separated.
     Each mailbox must be in the Exchange RBAC scope from step 5.
   - **Folder** — well-known folder name (default `Inbox`) or folder ID.
   - **Include attachments** — ingest safe attachments found on messages
     (checked by default).

5. Step 3: review the summary, choose **Test Connection**, and resolve any
   error before choosing **Create Source**.
6. Set a sync schedule if automatic sync is desired.

### What is synced

- **SharePoint**: each configured site is resolved, its libraries are listed,
  and the connector walks `/drives/{drive-id}/root/delta`. It downloads file
  bytes from `/drives/{drive-id}/items/{item-id}/content`. Folders and deleted
  items (`deleted` facet) are skipped. The `@odata.deltaLink` is saved as the
  sync cursor and reused on the next run; `@odata.nextLink` pages are followed
  to completion. A `410 Gone` / `resyncRequired` response restarts that drive
  from a full delta sync automatically.
- **Mail**: the connector walks
  `/users/{mailbox}/mailFolders/{folder}/messages/delta`. Removed messages
  (`@removed`) are skipped. Message MIME is fetched from
  `/users/{mailbox}/messages/{id}/$value` as `message/rfc822` (the same document
  shape as the IMAP connector). Attachments marked `hasAttachments` are listed
  from `/users/{mailbox}/messages/{id}/attachments`; `fileAttachment`
  `contentBytes` are decoded and pass the same MIME-type allowlist, extension
  blocklist and 50 MB size limit as email attachments. A `410 Gone` /
  `resyncRequired` response restarts that mailbox from a full delta sync.
- **Throttling**: Graph `429` and `5xx` responses are retried with the shared
  retry helper, honouring the `Retry-After` header.

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `Microsoft 365 authentication failed ... (invalid_client)` / `AADSTS7000215` | Wrong client secret value, or pasted the secret ID instead of the value; wrong tenant or client ID | Recreate/copy the secret **Value** and re-enter tenant ID, client ID and secret |
| `AADSTS65001` / consent error | Admin consent not granted | Grant admin consent for `Sites.Selected` and `Mail.Read` in Entra ID |
| SharePoint `404` or `accessDenied` | Site not granted to the app, or wrong site URL | Complete step 4 for that exact site URL |
| Mail `403 ErrorAccessDenied` | Mailbox outside the Exchange RBAC scope | Add the mailbox to the scope/group from step 5 and re-check the role assignment |
| Mail `404` on folder | Folder name not found in that mailbox | Use a well-known name such as `Inbox` or the folder ID |
| Repeated `410 resyncRequired` | Delta cursor invalidated (for example, long gap or site change) | The connector restarts a full sync automatically; no action needed unless it persists |
| Connection test times out | Outbound HTTPS to `login.microsoftonline.com` and `graph.microsoft.com` blocked | Allow those endpoints from the Townlight host |

## Security notes

- Use a dedicated app registration and grant only the sites and mailboxes that
  Townlight Records needs.
- The client secret is stored in the encrypted data-source configuration and is
  scrubbed from logs and error messages. It is never returned by the API.
- Secret expiry is controlled in Entra ID. Create a rotation reminder and update
  the data source before expiry.
- All synthetic tests use fake tenant/site/drive/mailbox IDs and mocked Graph
  responses; they never contact a real Microsoft 365 tenant.
