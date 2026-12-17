# Release Signing and Provenance

Townlight Records consumes the canonical Townlight release-provenance gate from
`townlight_core.release_provenance`. The local `scripts/verify-release-provenance.py`
wrapper exists only so repo workflows have a stable command.

GitHub release pages can show a "Verified" badge for the target commit even
when the release tag itself is lightweight or unsigned. Treat that badge as a
commit signal only. Under the strengthened model, the Git tag is a release
pointer and the trust artifact is the Sigstore-signed `release-attestation.json`
plus `release-attestation.json.bundle`.

The active release workflow now runs Townlight Core's adversarial provenance fixtures
before any build, builds the Windows installer, signs it with Azure Trusted
Signing before any checksum or attestation is produced, writes a checksum,
generates a schema-version-1 release attestation, signs it with GitHub Actions
OIDC via cosign, and verifies the attestation before the GitHub Release is
published. Existing releases are not modified by this wiring.

## Signing Posture (2026-12-17)

On 2026-12-17 Scott decided "Fix signing, then tag", replacing the April 2026
T5E posture = α (unsigned by design). The `build-windows-installer` job signs
`Townlight Records-<ver>-Setup.exe` with Azure Trusted Signing
(`azure/artifact-signing-action@v2`, endpoint `https://wcus.codesigning.azure.net`,
signing account `scottconverse-signing`, certificate profile
`ScottConversePublic`, RFC 3161 timestamp `http://timestamp.acs.microsoft.com`),
authenticating with the org Actions secrets `AZURE_CLIENT_ID`,
`AZURE_TENANT_ID`, and `AZURE_CLIENT_SECRET`. A fail-closed verification step
then requires `Get-AuthenticodeSignature` Status `Valid`, a signer subject
containing `CN=Scott Converse`, and a timestamp before the SHA-256, checksum,
attestation, and cosign bundle are produced. A `workflow_dispatch` dry run
(`windows_installer_dry_run=true`) runs only build, sign, verify, and
attestation and uploads the artifact without creating or publishing a release.

## Verification Shape

For a post-baseline release, auditors verify the release with the exact repo and
tag identity:

```bash
cosign verify-blob release-attestation.json \
  --bundle release-attestation.json.bundle \
  --certificate-identity "https://github.com/townlight/sunshine/.github/workflows/release.yml@refs/tags/<tag>" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

sha256sum -c "Townlight Records-<version>-Setup.exe.sha256"
python scripts/verify-release-provenance.py <tag> \
  --repo townlight/sunshine \
  --attestation release-attestation.json \
  --bundle release-attestation.json.bundle \
  --artifacts-dir .
```

## v1.4.10 CO-4 Ledger Statement

Historical pre-gate artifact: `v1.4.10`

Defect an outside auditor can verify:

- GitHub tag ref `refs/tags/v1.4.10` points directly at commit
  `d50b9ee75f5e0ce29fddfb22e5e53c4943c041b0`.
- The target commit is GitHub-verified and uses the GitHub web-flow identity.
- The release tag is lightweight, so there is no verified annotated tag object.
- Therefore v1.4.10 fails the strengthened release provenance bar.
- CO-4 records this release as `pre_gate_no_attestation_do_not_promote` in
  [`docs/ops/tier1-retrofit-ledger.md`](tier1-retrofit-ledger.md). No public
  release notes, tags, or assets were changed by that decision.

Reproducer:

```bash
python scripts/verify-release-provenance.py v1.4.10 --repo townlight/sunshine
```

Expected output:

```text
FAIL: Live release verification requires --attestation and --bundle under the Sigstore attestation provenance model.
```

Do not delete or recreate this release, edit its release notes, attach retrofit
attestation assets, mirror it, or promote it as an attested provenance baseline
without a future explicit release-class authorization and a new ledger entry.
