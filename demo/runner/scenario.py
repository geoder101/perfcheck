"""Collect and compare baseline and candidate runs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal

from .stack import (
    POLICY,
    PROMETHEUS_URL,
    CommandError,
    command,
    compose,
    wait_for_catalog,
)

if TYPE_CHECKING:
    from pathlib import Path

type Side = Literal["baseline", "candidate"]
type Implementation = Literal["baseline", "regressed"]
type Load = Literal["light", "heavy"]

WINDOW_SECONDS: Final = 330
WARMUP_SECONDS: Final = 60
TAIL_SECONDS: Final = 10
EXIT_COLLECTION: Final = 4
EXIT_INFRA: Final = 5
VERDICTS: Final = {0: "PASS", 1: "FAIL", 2: "INCONCLUSIVE"}


@dataclass(frozen=True, slots=True)
class Scenario:
    """An experiment with the same offered load on both sides."""

    candidate: Implementation
    load: Load
    description: str
    runs_per_side: int = 2


SCENARIOS: Final = {
    "control-light": Scenario("baseline", "light", "Same build, light load"),
    "control-heavy": Scenario("baseline", "heavy", "Same build, heavy load"),
    "regression-light": Scenario("regressed", "light", "Slower build, light load"),
    "regression-heavy": Scenario("regressed", "heavy", "Slower build, heavy load"),
    "insufficient-evidence": Scenario("regressed", "heavy", "One run per side", 1),
}
PROFILES: Final[dict[Load, tuple[int, int, int]]] = {
    "light": (10, 5, 10),
    "heavy": (50, 25, 50),
}


@dataclass(frozen=True, slots=True)
class RunRecord:
    """On-disk evidence and status for one run."""

    run_id: str
    start: str
    end: str
    load_log: str
    raw: str | None = None
    summary: str | None = None
    exit_code: int = 0
    message: str = ""


@dataclass(frozen=True, slots=True)
class Trial:
    """One load invocation and its collection interval."""

    run_id: str
    load: Load
    seconds: int

    def run(self, out: Path) -> RunRecord:
        """Warm up, run k6, and only then query the elapsed interval."""
        rate, vus, max_vus = PROFILES[self.load]
        duration = self.seconds + WARMUP_SECONDS + TAIL_SECONDS
        start = datetime.now(UTC).replace(microsecond=0) + timedelta(
            seconds=WARMUP_SECONDS
        )
        end = start + timedelta(seconds=self.seconds)
        load = command(
            "podman",
            "compose",
            "-f",
            "compose.yaml",
            "exec",
            "-T",
            "k6",
            "k6",
            "run",
            "--quiet",
            "-e",
            f"RATE={rate}",
            "-e",
            f"VUS={vus}",
            "-e",
            f"MAX_VUS={max_vus}",
            "-e",
            f"DURATION={duration}s",
            "/scripts/load.js",
            timeout=duration + 60,
        )
        log = f"logs/{self.run_id}.log"
        _ = (out / log).write_text(load.stdout + load.stderr, encoding="utf-8")
        window = RunRecord(self.run_id, start.isoformat(), end.isoformat(), log)
        if load.returncode or datetime.now(UTC) < end:
            return replace(
                window,
                exit_code=EXIT_COLLECTION,
                message=f"k6 load failed (exit {load.returncode}); see {log}",
            )
        return self.collect(out, window)

    def collect(self, out: Path, window: RunRecord) -> RunRecord:
        """Collect and summarize the same immutable time window."""
        raw = f"runs/{self.run_id}.json"
        summary = f"summaries/{self.run_id}.json"
        collect = command(
            "perfcheck",
            "collect",
            "--policy",
            str(POLICY),
            "--run-id",
            self.run_id,
            "--start",
            window.start,
            "--end",
            window.end,
            "--prometheus-url",
            PROMETHEUS_URL,
            "--out",
            str(out / raw),
        )
        if collect.returncode:
            return replace(
                window,
                raw=raw if (out / raw).is_file() else None,
                exit_code=collect.returncode,
                message=(collect.stderr or collect.stdout).strip(),
            )
        result = command(
            "perfcheck",
            "summarize",
            "--policy",
            str(POLICY),
            "--run",
            str(out / raw),
            "--out",
            str(out / summary),
        )
        return replace(
            window,
            raw=raw,
            summary=None if result.returncode else summary,
            exit_code=result.returncode,
            message=(result.stderr or result.stdout).strip()
            if result.returncode
            else "",
        )


@dataclass(frozen=True, slots=True)
class Outcome:
    """Comparison exit status and any operational diagnostic."""

    exit_code: int
    message: str = ""


def compare(out: Path, runs: dict[Side, list[RunRecord]]) -> Outcome:
    """Compare complete cohorts and distinguish operational failure from a verdict."""
    failed = [
        record for cohort in runs.values() for record in cohort if record.exit_code
    ]
    if failed:
        return Outcome(
            max(record.exit_code for record in failed),
            f"{len(failed)} trial(s) failed; see manifest.json",
        )
    args: list[str] = []
    options: tuple[tuple[Side, str], ...] = (
        ("baseline", "--baseline"),
        ("candidate", "--current"),
    )
    for side, option in options:
        summaries = [
            str(out / record.summary) for record in runs[side] if record.summary
        ]
        if not summaries:
            return Outcome(
                EXIT_COLLECTION, f"No usable {side} summaries; see manifest.json"
            )
        for summary in summaries:
            args.extend((option, summary))
    result = command(
        "perfcheck",
        "compare",
        "--policy",
        str(POLICY),
        *args,
        "--report-json",
        str(out / "compare.json"),
        "--report-md",
        str(out / "compare.md"),
        "--seed",
        "20260101",
    )
    message = "" if result.returncode in VERDICTS else (result.stderr or result.stdout)
    return Outcome(result.returncode, message.strip())


@dataclass(frozen=True, slots=True)
class Experiment:
    """A named scenario execution with an isolated output directory."""

    name: str
    seconds: int
    out: Path

    def run(self) -> Outcome:
        """Switch only catalog and record evidence for both cohorts."""
        scenario = SCENARIOS[self.name]
        self.out.mkdir(parents=True)
        for child in ("runs", "summaries", "logs"):
            (self.out / child).mkdir()
        runs: dict[Side, list[RunRecord]] = {"baseline": [], "candidate": []}
        phases: tuple[tuple[Side, Implementation], ...] = (
            ("baseline", "baseline"),
            ("candidate", scenario.candidate),
        )
        try:
            for side, implementation in phases:
                _ = compose(
                    "up",
                    "-d",
                    "--force-recreate",
                    "--no-deps",
                    "catalog",
                    implementation=implementation,
                )
                wait_for_catalog(implementation)
                for index in range(scenario.runs_per_side):
                    run_id = f"{self.name}-{self.out.name}-{side}-{index}"
                    runs[side].append(
                        Trial(run_id, scenario.load, self.seconds).run(self.out)
                    )
            outcome = compare(self.out, runs)
        except (CommandError, OSError) as exc:
            outcome = Outcome(EXIT_INFRA, str(exc))
        manifest = {
            "scenario": self.name,
            "configuration": asdict(scenario),
            "measurement_seconds": self.seconds,
            "verdict": VERDICTS.get(outcome.exit_code),
            "exit_code": outcome.exit_code,
            "message": outcome.message,
            "runs": {
                side: [asdict(record) for record in records]
                for side, records in runs.items()
            },
        }
        _ = (self.out / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        return outcome
