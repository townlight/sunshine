from pathlib import Path

import yaml


RELEASE_WORKFLOW = Path(".github/workflows/release.yml")


def _workflow() -> dict:
    data = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _triggers(workflow: dict) -> dict:
    # PyYAML 1.1 treats the key "on" as boolean True.
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    return triggers


def test_release_workflow_dispatch_release_tag_contract() -> None:
    workflow = _workflow()
    workflow_dispatch = _triggers(workflow)["workflow_dispatch"]
    release_tag = workflow_dispatch["inputs"]["release_tag"]

    assert release_tag["required"] is True
    assert release_tag["default"] == "v1.8.3"


def test_release_workflow_cleanroom_release_gate_contract() -> None:
    workflow_text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    release_notes_template = Path(".github/release-notes-v15-template.md").read_text(
        encoding="utf-8"
    )
    workflow = _workflow()
    jobs = workflow["jobs"]

    assert jobs["publish-release"]["needs"] == ["release-cleanroom-rehearsal"]
    assert "release-cleanroom-rehearsal" in jobs
    assert "townlight-cleanroom=1" in workflow_text
    assert "system prune" not in workflow_text
    assert (
        "Cleanroom rehearsal: PASSED in workflow run ${WORKFLOW_RUN_ID}"
        in release_notes_template
    )
    assert "Verified clean install of ${WHEEL_URL} from cold caches" in release_notes_template


def test_release_workflow_signing_precedes_checksum_and_attestation() -> None:
    workflow = _workflow()
    steps = workflow["jobs"]["build-windows-installer"]["steps"]
    names = [step.get("name", "") for step in steps]

    sign_index = next(
        i for i, step in enumerate(steps)
        if step.get("uses") == "azure/artifact-signing-action@c7ab2a863ab5f9a846ddb8265964877ef296ee82"
    )
    sign_step = steps[sign_index]
    assert sign_step["with"]["endpoint"] == "https://wcus.codesigning.azure.net"
    assert sign_step["with"]["signing-account-name"] == "scottconverse-signing"
    assert sign_step["with"]["certificate-profile-name"] == "ScottConversePublic"
    assert (
        sign_step["with"]["timestamp-rfc3161"]
        == "http://timestamp.acs.microsoft.com"
    )
    assert sign_step["with"]["azure-client-id"] == "${{ secrets.AZURE_CLIENT_ID }}"
    assert sign_step["with"]["azure-tenant-id"] == "${{ secrets.AZURE_TENANT_ID }}"
    assert (
        sign_step["with"]["azure-client-secret"]
        == "${{ secrets.AZURE_CLIENT_SECRET }}"
    )

    verify_index = names.index("Verify installer Authenticode signature")
    verify_run = "\n".join(
        str(step.get("run", "")) for step in steps[verify_index : verify_index + 1]
    )
    assert "Get-AuthenticodeSignature" in verify_run
    assert 'Status -ne "Valid"' in verify_run
    assert "CN=Scott Converse" in verify_run
    assert "TimeStamperCertificate" in verify_run

    locate_index = names.index("Locate installer artifact")
    checksum_index = names.index("Write checksum file")
    attestation_index = names.index("Build release attestation")
    assert sign_index < verify_index < locate_index < checksum_index < attestation_index


def test_release_workflow_dry_run_input_runs_only_installer_job() -> None:
    workflow = _workflow()
    dry_run = _triggers(workflow)["workflow_dispatch"]["inputs"]["windows_installer_dry_run"]
    assert dry_run["type"] == "boolean"
    assert dry_run["default"] is False

    jobs = workflow["jobs"]
    build_if = jobs["build-windows-installer"]["if"]
    assert "inputs.windows_installer_dry_run == true" in build_if
    assert "github.event_name == 'push'" in build_if
    for skipped in ("cleanroom-rehearsal", "preflight", "verify-release-linux"):
        assert "windows_installer_dry_run == true" not in jobs[skipped]["if"]
        if skipped == "cleanroom-rehearsal":
            assert "windows_installer_dry_run != true" in jobs[skipped]["if"]
    for guarded in ("create-draft-release", "release-cleanroom-rehearsal", "publish-release"):
        assert "windows_installer_dry_run != true" in jobs[guarded]["if"]


def test_release_workflow_cleanroom_wheel_install_keeps_pinned_core() -> None:
    workflow = _workflow()
    for job_name, step_names in (
        ("cleanroom-rehearsal", ("Install published wheel from release URL",)),
        ("release-cleanroom-rehearsal", ("Install uploaded wheel in cleanroom venv",)),
    ):
        steps = workflow["jobs"][job_name]["steps"]
        runs = {
            step.get("name", ""): str(step.get("run", ""))
            for step in steps
            if step.get("name", "") in step_names
        }
        assert len(runs) == 1
        run = next(iter(runs.values()))
        # The pinned Core wheel is installed first into the fresh venv and is
        # not on PyPI; forcing reinstall would make pip re-resolve it.
        assert run.index("scripts/install-core-candidate.py") < run.index('install --no-cache-dir')
        assert "--force-reinstall" not in run
