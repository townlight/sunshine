# Support

## Windows 1.13.0.2 current release

Townlight for Windows 1.13.0.2 is the current signed public beta. See the [release notes](https://github.com/townlight/townlight/releases/tag/townlight-windows-v1.13.0.2) and [acceptance record](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.13.0.2/ACCEPTANCE-Windows-1.13.0.2.md).

Townlight for Windows 1.13.0.2 was tested on the exact signed installer: a fresh installation and upgrades from 1.10.0.1, 1.11.0.1, 1.12.0.1 and 1.13.0.1 passed, and uninstall kept every city data file unchanged. These tests use synthetic data and a test portal, not real city data.

## Earlier release: shared meeting imports · Windows 1.8.1.1

Windows 1.8.1.1 added shared meeting imports for 31 source families, with 34 supported source/format pairs. Installed Windows Sandbox checks exercised preview, save and durable readback using public captures and fixtures, plus the documented Townlight handoffs. These checks do not establish automatic discovery on every live portal or a complete retest of every module.

[All 31 sources, formats and handoffs](https://townlight.github.io/manuals/meeting-imports.html) · [Installed acceptance](https://github.com/townlight/townlight/releases/download/townlight-windows-v1.8.1.1/ACCEPTANCE-Windows-1.8.1.1.md).

Windows 1.8.1.1 has fresh-install acceptance. An in-place upgrade to 1.8.1.1 was not exercised. The previous Windows 1.8.0.1 release tested upgrade from 1.7.2.1; that result applies to 1.8.0.1. Before an existing-city evaluation, back up city data and settings, close Townlight, keep the existing %LOCALAPPDATA%\CivicSuite profile, and use the same Windows account. Keep the prior installer and a restore path. Station continues to use its separately configured service.

The Windows 1.8.1.1 accepted MSI contains Townlight Runtime 0.3.1 and Meetings 1.0.6 distributions. Its health version strings still report Runtime 0.3.0 and Meetings 1.0.5. Default-branch source corrects those display strings; the signed MSI and its exact build source remain unchanged.


Townlight Records is an open-source, locally-hosted FOIA / public-records management system. Support is community-driven via GitHub.

## Where to ask

| Question type | Where |
|---|---|
| Usage / how-to | [GitHub Discussions](https://github.com/townlight/sunshine/discussions) |
| Bugs and defects | [GitHub Issues](https://github.com/townlight/sunshine/issues) — use the bug report template |
| Feature requests | [GitHub Issues](https://github.com/townlight/sunshine/issues) — use the feature request template |
| Documentation gaps | [GitHub Issues](https://github.com/townlight/sunshine/issues) — use the documentation template |
| Security reports | See [SECURITY.md](SECURITY.md) — do not open public issues for security concerns |

## Before opening an issue

1. Check the [README](README.md), [USER-MANUAL](USER-MANUAL.md), and [docs/index.html](docs/index.html).
2. Search existing [Issues](https://github.com/townlight/sunshine/issues?q=is%3Aissue) and [Discussions](https://github.com/townlight/sunshine/discussions) for the same topic.
3. Confirm you are on the latest release (see [CHANGELOG](CHANGELOG.md)).

## Response expectations

This is a small open-source project. Maintainer response time varies. Pull requests with reproductions or proposed fixes are accepted faster than reports alone.

## Commercial support

Not currently offered. Municipal evaluators interested in deployment assistance should open a Discussion in the General category.
