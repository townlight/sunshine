from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
DETECT = ROOT / "scripts" / "detect_hardware.sh"

_BASH_CANDIDATES = [
    shutil.which("bash"),
    r"C:\Program Files\Git\bin\bash.exe",
]
BASH = next((p for p in _BASH_CANDIDATES if p and Path(p).is_file()), None)

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not found")


def _run_detect_with_meminfo(tmp_path: Path, total_kb: int) -> subprocess.CompletedProcess[str]:
    # Write the fake meminfo in the temp cwd and pass a relative path so the
    # test works the same on Windows (Git Bash) and Linux.
    (tmp_path / "meminfo").write_text(f"MemTotal:       {total_kb} kB\n", encoding="utf-8")
    env = os.environ.copy()
    env["TOWNLIGHT_RECORDS_MEMINFO_FILE"] = "meminfo"
    env.pop("HARDWARE_CONSTANTS_ONLY", None)
    return subprocess.run(
        [str(BASH), DETECT.as_posix()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_shell_syntax_ok() -> None:
    for script in (INSTALL, DETECT):
        result = subprocess.run(
            [str(BASH), "-n", script.as_posix()],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_ram_gate_accepts_real_32gb_memtotal(tmp_path: Path) -> None:
    result = _run_detect_with_meminfo(tmp_path, 32767684)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RAM: 31 GB total" in result.stdout


def test_ram_gate_rejects_below_90_percent_of_floor(tmp_path: Path) -> None:
    # 90% of 32 GiB = 30198988 kB in integer arithmetic; 30000000 kB is below it.
    result = _run_detect_with_meminfo(tmp_path, 30000000)
    assert result.returncode == 1
    assert "minimum of 32 GB RAM" in result.stdout
    assert "Found: 28 GB" in result.stdout


def test_ram_gate_rejects_16gb(tmp_path: Path) -> None:
    result = _run_detect_with_meminfo(tmp_path, 16000000)
    assert result.returncode == 1
    assert "minimum of 32 GB RAM" in result.stdout
    assert "Found: 15 GB" in result.stdout


def test_portal_mode_block_survives_set_u_when_unset() -> None:
    source = INSTALL.read_text(encoding="utf-8")
    start = source.index('    if [ -n "${TOWNLIGHT_RECORDS_PORTAL_MODE:-}" ]; then')
    end = source.index("    # Persist the chosen mode into .env")
    block = source[start:end]
    assert block.rstrip().endswith("fi")

    script = "set -euo pipefail\n" + block + '\necho "FINAL=$PORTAL_MODE_CHOICE"\n'
    env = os.environ.copy()
    env.pop("TOWNLIGHT_RECORDS_PORTAL_MODE", None)
    result = subprocess.run(
        [str(BASH), "-c", script],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "PORTAL_MODE=private (non-interactive install, default)" in result.stdout
    assert "FINAL=private" in result.stdout


def test_docker_group_permission_message_replaces_false_daemon_error() -> None:
    text = INSTALL.read_text(encoding="utf-8")

    after_install = text.split("curl -fsSL https://get.docker.com | sh", 1)[1].split(
        'elif [ "$OS" = "Darwin" ]', 1
    )[0]
    assert "newgrp docker" in after_install
    assert "Log out and back in" in after_install
    assert "exit 1" in after_install

    docker_check = text.split("if ! docker info &>/dev/null; then", 1)[1].split(
        'echo "[OK] Docker', 1
    )[0]
    assert "sudo -n docker info" in docker_check
    assert "/var/run/docker.sock" in docker_check
    assert "not in the 'docker' group" in docker_check
    assert docker_check.index("not in the 'docker' group") < docker_check.index(
        "Docker daemon is not running"
    )


def test_install_stops_existing_stack_without_deleting_volumes() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "ps -aq 2>/dev/null" in text
    start = text.index('if [ -n "$(docker compose $COMPOSE_FILES ps -aq 2>/dev/null)" ]; then')
    end = text.index("echo \">>> Starting database and cache...\"", start)
    block = text[start:end]
    assert "docker compose $COMPOSE_FILES down" in block
    assert "down -v" not in block
    assert "down --volumes" not in block
