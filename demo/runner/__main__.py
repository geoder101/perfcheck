"""Command-line interface for the standalone demo."""

from datetime import UTC, datetime
from typing import Annotated, Final

import typer

from .scenario import EXIT_INFRA, SCENARIOS, VERDICTS, WINDOW_SECONDS, Experiment
from .stack import DEMO_DIR, CommandError, compose, wait_for_catalog

cli: Final = typer.Typer(no_args_is_help=True, add_completion=False)


@cli.command()
def init() -> None:
    """Build and start the local demo stack."""
    _ = compose("up", "-d", "--build")
    _ = compose("up", "-d", "--force-recreate", "--no-deps", "catalog", "k6", "grafana")
    wait_for_catalog("baseline")
    typer.echo("Stack ready. Run: uv run python -m runner run -s control-light")


@cli.command()
def down() -> None:
    """Remove demo containers, keeping the Prometheus volume."""
    _ = compose("down", "--remove-orphans")
    typer.echo("Stack stopped; Prometheus data volume retained.")


@cli.command()
def status() -> None:
    """Show Compose service status."""
    typer.echo(compose("ps"), nl=False)


@cli.command()
def scenarios() -> None:
    """List the available experiments."""
    for name, scenario in SCENARIOS.items():
        typer.echo(f"{name:<22} {scenario.description}")


@cli.command()
def run(
    scenario: Annotated[
        list[str],
        typer.Option("--scenario", "-s", help="Repeat for multiple scenarios."),
    ],
    load_seconds: Annotated[
        int,
        typer.Option(
            min=1, help="Measurement seconds per run, excluding warm-up and tail."
        ),
    ] = WINDOW_SECONDS,
) -> None:
    """Run one or more scenarios and return the highest exit status."""
    unknown = sorted(set(scenario) - SCENARIOS.keys())
    if unknown:
        msg = f"unknown scenario: {', '.join(unknown)}; see the scenarios command"
        raise typer.BadParameter(msg, param_hint="--scenario")
    overall = 0
    for name in scenario:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        out = DEMO_DIR / "out" / name / stamp
        typer.echo(f"Running {name}; output: {out}")
        outcome = Experiment(name, load_seconds, out).run()
        verdict = VERDICTS.get(outcome.exit_code, "NO VERDICT")
        typer.echo(f"{name}: {verdict} (exit {outcome.exit_code})")
        if outcome.message:
            typer.echo(outcome.message, err=True)
        overall = max(overall, outcome.exit_code)
    raise typer.Exit(overall)


if __name__ == "__main__":
    try:
        cli()
    except (CommandError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise SystemExit(EXIT_INFRA) from None
