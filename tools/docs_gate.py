"""Run the authoritative Sphinx build only when documentation inputs changed.

Render inputs are hashed by ``tools.docs_inputs``. When that hash matches the
last successful build and the built HTML still exists, the gate treats the
retained documentation as up to date and skips the rebuild; pass ``--fresh`` to
force one regardless. ``--dev`` selects browser-side MathJax and Mermaid with
separate output and cache state; it never satisfies the production SVG gate.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING, Final

from tools.docs_inputs import docs_input_sha, docs_root, lock_build

if TYPE_CHECKING:
    from pathlib import Path

_ROOT = docs_root()
_STORED_KEY: Final = _ROOT / ".docs_inputs_sha"
_BUILT_INDEX = _ROOT / "docs" / "_build" / "html" / "index.html"
_DEV_STORED_KEY: Final = _ROOT / ".docs_dev_inputs_sha"
_DEV_BUILT_INDEX = _ROOT / "docs" / "_build-dev" / "html" / "index.html"


def _mermaid_cli_env() -> dict[str, str]:
    """Forward a provisioned Mermaid CLI entry point into the Sphinx build."""
    environment = os.environ.copy()
    cli = _ROOT / "tools/docs/node_modules/@mermaid-js/mermaid-cli/src/cli.js"
    if cli.is_file():
        environment["PERFCHECK_MERMAID_CLI"] = str(cli)
    return environment


def _execute_build(command: list[str], cwd: Path, env: dict[str, str]) -> int:
    """Run one uv-wrapped sphinx-build step and return its exit code."""
    return subprocess.run(  # noqa: S603 - uv is the repository's manager.
        ["uv", "run", "--group", "docs", *command],  # noqa: S607 - uv is the repository's manager.
        cwd=cwd,
        env=env,
        check=False,
    ).returncode


def is_up_to_date(key: str, *, dev: bool = False) -> bool:
    """Return True when the stored input hash matches and the HTML index exists."""
    stored_key = _DEV_STORED_KEY if dev else _STORED_KEY
    built_index = _DEV_BUILT_INDEX if dev else _BUILT_INDEX
    stored = (
        stored_key.read_text(encoding="utf-8").strip() if stored_key.is_file() else None
    )
    return stored == key and built_index.is_file()


def main() -> int:
    """Skip the rebuild when render inputs are unchanged; always fail on warnings."""
    args = sys.argv[1:]
    dev = "--dev" in args
    stored_key = _DEV_STORED_KEY if dev else _STORED_KEY
    output = str(_ROOT / "docs" / ("_build-dev" if dev else "_build"))
    environment = _mermaid_cli_env()
    with lock_build():
        key = docs_input_sha()
        if "--fresh" not in args and is_up_to_date(key, dev=dev):
            _ = sys.stdout.write("docs up to date; skipping rebuild\n")
            return 0
        stored_key.unlink(missing_ok=True)
        clean_exit = _execute_build(
            ["sphinx-build", "-M", "clean", "docs", output],
            _ROOT,
            environment,
        )
        if clean_exit != 0:
            return clean_exit
        html_exit = _execute_build(
            [
                "sphinx-build",
                "-M",
                "html",
                "docs",
                output,
                "-E",
                "-a",
                "-W",
                *(["-t", "dev-rendering"] if dev else []),
            ],
            _ROOT,
            environment,
        )
        if html_exit == 0:
            _ = stored_key.write_text(key, encoding="utf-8")
    return html_exit


if __name__ == "__main__":
    sys.exit(main())
