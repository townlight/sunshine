## About this release

Townlight Records is an open-source, locally-hosted AI system for municipal open-records request processing. Every deployment is a sovereign instance owned by the city — no cloud, no telemetry, no outbound data transfer.

**Windows installer is UNSIGNED by design.** On first run, Windows SmartScreen will show "Windows protected your PC — Unknown publisher." To proceed: click **More info** → **Run anyway**, then confirm UAC. See [installer/windows/README.md](../blob/master/installer/windows/README.md) for the full remediation walkthrough.

## Release provenance

Post-baseline releases include `release-attestation.json` and
`release-attestation.json.bundle`. The Git tag is a release pointer; the
Sigstore-signed attestation is the trust artifact. Verify the attestation with
the exact `townlight/sunshine` workflow identity printed in the release
notes and then verify the installer checksum sidecar plus package checksums.

## Downloads

- **Windows double-click installer:** `Townlight Records-<version>-Setup.exe` (bundled with `.sha256` checksum sidecar for `Get-FileHash` verification).
- **Python package assets:** `townlight_records-<version>-py3-none-any.whl`, `townlight_records-<version>.tar.gz`, and `SHA256SUMS.txt` for direct-pip release URL consumers.
- **Linux / macOS guided-script install:** clone the repo at this tag and run `./install.sh` — see [README.md](../blob/master/README.md) and [USER-MANUAL.md](../blob/master/USER-MANUAL.md) for prerequisites and a step-by-step walkthrough.

Cross-platform native installer parity is explicit follow-on work, not shipped in this release.

## Docs

- [README](../blob/master/README.md) · [USER-MANUAL](../blob/master/USER-MANUAL.md) · [Canonical spec](../blob/master/docs/UNIFIED-SPEC.md) · [CHANGELOG](../blob/master/CHANGELOG.md)

---

## What's in this release

1.8.0 and 1.8.1 were tagged but never published.

First standalone Townlight Records release since v1.7.3. The product is now named Townlight Records (previously CivicRecords AI / CivicSunshine).

### Added
- Massachusetts public-records exemption rules covering every clause of G.L. c. 4 § 7(26), so the exemption reviewer recognizes every Massachusetts statutory exemption.
- Microsoft 365 connectors: SharePoint document libraries through Microsoft Graph with the Sites.Selected permission, and Microsoft 365 mail through Microsoft Graph scoped with Exchange role-based access control. Includes an administrator setup guide. Not yet tested against a real Microsoft 365 tenant.

### Fixed
- Linux installation works on a fresh 32 GB Ubuntu server: fixed a `set -u` crash, corrected the 32 GB RAM prerequisite gate, and clarified the Docker group message.
- Records services restart automatically after a server reboot, and Townlight Core is pinned to commit c1e2bbc9 so the catalog reload survives restarts.
- CI and release gates recognize the current Windows maintenance release and pass with the updated npm advisories.
- The release verification gate checks out and installs the pinned sibling packages, installs PostGIS, and installs Playwright Chromium before the frontend tests.
- The release cleanroom rehearsal installs the uploaded wheel without forcing pip to re-resolve the pinned Townlight Core dependency, which is not on PyPI.
