"""Run commands against the local demo stack."""

import shutil
import subprocess
from pathlib import Path
from time import monotonic, sleep
from typing import Final

DEMO_DIR: Final = Path(__file__).resolve().parents[1]
POLICY: Final = DEMO_DIR / "policies" / "demo-policy.json"
PROMETHEUS_URL: Final = "http://127.0.0.1:9090"


class CommandError(RuntimeError):
    """An external command failed or did not become ready."""


def command(
    executable: str, *args: str, timeout: int = 120
) -> subprocess.CompletedProcess[str]:
    """Run a trusted local tool without a shell."""
    path = shutil.which(executable)
    if path is None:
        msg = f"{executable} is not available on PATH"
        raise CommandError(msg)
    try:
        result = subprocess.run(  # noqa: S603 - resolved local binary, no shell
            [path, *args],
            cwd=DEMO_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"{executable} {' '.join(args[:4])} exceeded {timeout}s"
        output = exc.stdout or b""
        errors = exc.stderr or b""
        diagnostic = (output + errors).decode("utf-8", errors="replace").strip()
        if diagnostic:
            msg = f"{msg}\n{diagnostic}"
        raise CommandError(msg) from exc
    if result.returncode < 0:
        msg = f"{executable} terminated by signal {-result.returncode}"
        diagnostic = (result.stderr or result.stdout).strip()
        if diagnostic:
            msg = f"{msg}: {diagnostic}"
        raise CommandError(msg)
    return result


def compose(*args: str, implementation: str = "baseline") -> str:
    """Run a Compose command and preserve its diagnostic on failure."""
    files = ("-f", "compose.regressed.yaml") if implementation == "regressed" else ()
    timeout = 900 if "--build" in args else 120
    result = command(
        "podman", "compose", "-f", "compose.yaml", *files, *args, timeout=timeout
    )
    if result.returncode:
        msg = f"compose {args[0]} exited {result.returncode}: {result.stderr.strip()}"
        raise CommandError(msg)
    return result.stdout


def wait_for_catalog(implementation: str) -> None:
    """Wait until the requested implementation reports ready."""
    deadline = monotonic() + 30
    while True:
        probe = command(
            "podman",
            "compose",
            "-f",
            "compose.yaml",
            "exec",
            "-T",
            "catalog",
            "python",
            "-c",
            """import json
import sys
import urllib.request
with urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2) as response:
    actual = json.load(response).get('implementation')
if actual != sys.argv[1]:
    sys.exit(f'expected {sys.argv[1]}, got {actual}')
""",
            implementation,
        )
        if probe.returncode == 0:
            return
        if monotonic() >= deadline:
            msg = f"catalog readiness probe failed: {probe.stderr.strip()}"
            raise CommandError(msg)
        sleep(1)
