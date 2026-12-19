# Catalog search performance demo

Run a real performance comparison against a local HTTP service. k6 sends
search traffic, Prometheus scrapes request latency, and the `perfcheck` CLI
collects raw observations, summarizes each run, and compares the two cohorts.
Grafana lets you inspect request rate, latency, and queue depth while the demo
runs. Nothing is sent to an external benchmark target.

## How it works

```text
k6 -> catalog HTTP service -> Prometheus metrics
                                  |
                    +-------------+-------------+
                    |                           |
                 Grafana                 perfcheck CLI
                                        collect -> summarize -> compare
```

The host-side runner changes the catalog implementation, launches load inside
the k6 container, and invokes perfcheck after each measurement window has elapsed.
Only the catalog installs the application; the observability and load containers
use their own images. The runner's Python environment stays outside the containers.

| Directory or file | Purpose |
| --- | --- |
| `app/` | Independently packaged catalog service and its container build |
| `runner/` | Scenario orchestration through the Compose and perfcheck CLIs |
| `load/k6/` | Arrival-rate load script and image |
| `prometheus/`, `grafana/` | Scraping, datasource, and dashboard configuration |
| `policies/demo-policy.json` | Verified policy defining the comparison |
| `compose.yaml`, `compose.regressed.yaml` | Local stack and slower-build override |
| `justfile` | Shortcuts scoped to this demo |
| `out/` | Ignored evidence from scenario executions |

## Prerequisites

- A checkout of the perfcheck repository, with Python 3.14 and [uv](https://docs.astral.sh/uv/).
- Rootless [Podman](https://podman.io/) with a working `podman compose` provider.
  The demo is intended for local Linux; it is not the perfcheck development container.
- Free loopback ports `8080`, `9090`, and `3000`, plus network access on first setup
  to fetch dependencies and container images.

The catalog is published at `http://127.0.0.1:8080`, leaving port `8000` free for
the documentation preview. Inside the container network it listens on port `8000`.

`demo/` has its own `pyproject.toml`, `uv.lock`, and virtual environment. It
installs the checkout's perfcheck as a local package dependency and invokes its
CLI, not its Python internals. You do not need to run `just sync` in the repository
root. The catalog image builds its own small uv project from `app/` and does not
install perfcheck or the host development tools.

## Quick start

From the repository root:

```bash
cd demo
uv sync --locked
uv run --locked python -m runner init
uv run --locked python -m runner status
uv run --locked python -m runner scenarios
uv run --locked python -m runner run --scenario control-light
```

Allow about **27 minutes** for a four-run experiment at the default duration.
Run only one experiment at a time: they share the catalog service and scrape
target. The runner prints the output directory at the start of each scenario.

### Optional just shortcuts

If [just](https://just.systems/) is installed, `demo/justfile` provides shortcuts
for this standalone demo. Run them from `demo/`; they use its own uv project and
environment, independently of the repository-root recipes:

```bash
just sync
just init
just status
just scenarios
just run -s control-light
just down
```

Use `just --list` to see all shortcuts and `just check` for the demo's quality
checks. The equivalent `uv` commands remain available without just.

To select this justfile from the repository root, use
`just --justfile demo/justfile <recipe>`. Recipes still run from `demo/`.

### Short plumbing check

For a roughly four-minute plumbing check, run:

```bash
uv run --locked python -m runner run -s insufficient-evidence --load-seconds 30
```

This still sends real traffic and exercises collection, summarization, and
comparison. Expect `INCONCLUSIVE` (exit `2`): the short window and the small
cohort are deliberately below the policy's evidence requirements. Check that
the individual runs in `manifest.json` have exit `0`; otherwise the smoke check
did not collect usable raw data. Omit `--load-seconds` for a normal comparison.

## Scenarios

| Scenario | Baseline vs. candidate | Offered load | Runs per side | Intended outcome |
| --- | --- | ---: | ---: | --- |
| `control-light` | Baseline vs. itself | 10 requests/s | 2 | `PASS` |
| `control-heavy` | Baseline vs. itself | 50 requests/s | 2 | `PASS` |
| `regression-light` | Baseline vs. slower implementation | 10 requests/s | 2 | `FAIL` |
| `regression-heavy` | Baseline vs. slower implementation | 50 requests/s | 2 | `FAIL` |
| `insufficient-evidence` | Baseline vs. slower implementation | 50 requests/s | 1 | `INCONCLUSIVE` |

Both implementations return the same search results; the slower one does more
work. The rates above are k6's offered rates, not guaranteed throughput. A busy
host can change the observed verdict or exhaust the load generator's virtual
users; inspect the load logs and metrics instead of interpreting any single
verdict as a production performance guarantee. Two runs per side are a demo
minimum, not a recommendation for benchmarking in CI.

Repeat `--scenario` (or `-s`) to run multiple scenarios sequentially. Exit codes
are `0` for pass, `1` for regression, `2` for inconclusive, `3` for rejected
perfcheck input, `4` for load or collection failure, and `5` for runner or
stack failure. The runner returns the highest scenario exit code when asked to
run more than one. A regression scenario intentionally exits nonzero.

For example, run a control followed by a regression:

```bash
just run -s control-light -s regression-light
```

### What the verdict measures

The policy compares **mean server-side search latency in seconds**, using a
30-second rolling Prometheus rate sampled every 15 seconds. The measurement
includes waiting for a worker and executing the search; it does not include
network transit or writing the HTTP response. Only successful searches enter the
latency histogram. Request errors remain visible in k6 logs and Grafana, and a
k6 HTTP failure rate of 1% or higher rejects the load run.

The practical threshold is an absolute **0.01 seconds (10 ms)**, not 1%. A
`FAIL` means the cohort comparison found a regression under that policy; a
`PASS` means no regression was established under its decision rules, not that
the two implementations have identical timing. `INCONCLUSIVE` means the policy
could not make a supported decision. Inspect `compare.md` for the specific reason.

A normal run must satisfy the policy's minimum 300-second analysis window,
20 usable points, and coverage requirements. Shortening `--load-seconds` is useful
for checking the plumbing, but does not relax those requirements. The dashboard's
p50 and p95 panels are diagnostic views, not the statistic used for the verdict.

### Catalog behavior

The catalog contains 300 deterministic products. Both implementations use the
same search rules; the regressed implementation adds CPU work without changing
results. Four worker threads take searches from a FIFO queue, with a 30-second
budget covering both queueing and execution. Exhausting that budget returns HTTP
500; work that has not started is cancelled.

`GET /api/search` accepts these query parameters:

| Parameter | Default | Behavior |
| --- | --- | --- |
| `q` (or `query`) | Empty | Case-insensitive name-token matching; a nonempty `q` takes precedence |
| `category` | All categories | Exact season filter: `spring`, `summer`, `autumn`, or `winter` |
| `sort` | `relevance` | `relevance`, `price_asc`, or `price_desc`; unknown values return HTTP 400 |
| `limit` | `10` | Positive integer; invalid values return HTTP 400 |

With no matching query tokens, the service falls back to products in the selected
category. It sorts the full matching set before applying `limit`. Relevance ties
use product-ID order; price ties retain relevance order. For example:

```text
http://127.0.0.1:8080/api/search?q=cotton%20summer&category=summer&sort=price_asc&limit=3
```

## Observe and inspect

- Catalog: [health](http://127.0.0.1:8080/health) and [metrics](http://127.0.0.1:8080/metrics).
- Prometheus: [targets](http://127.0.0.1:9090/targets), where `catalog` should be up.
- Grafana: [catalog dashboard](http://127.0.0.1:3000/d/perfcheck-catalog-demo)
  in the `perfcheck` folder. Sign in with Grafana's local administrator account
  if prompted.

The runner recreates **only the catalog** once before each phase, not before
each individual run. Its in-memory counters reset, but Prometheus continues
scraping and retains previous samples. Each load launch has its own 60-second
warm-up, 330-second measurement window by default, and a 10-second load tail.
The warm-up populates the latency query's 30-second lookback. Collection queries
the elapsed window after k6 finishes; it does not query future timestamps.

Each invocation writes to an ignored `out/<scenario>/<UTC timestamp>/` directory
under `demo/`:

| Path | Contents |
| --- | --- |
| `manifest.json` | Scenario settings, verdict or operational error, and per-run windows, statuses, and relative artifact paths |
| `runs/` | Raw `perfcheck collect` artifacts, including diagnostic records for failed collections when available |
| `summaries/` | Run summaries produced by `perfcheck summarize` |
| `logs/` | k6 output, including request failures and dropped iterations |
| `compare.json`, `compare.md` | Structured and readable reports when comparison runs successfully |

Start with `compare.md` to read a verdict or with the manifest and load logs
when no report was produced. For benchmark details see the [demo policy](policies/demo-policy.json).
For an offline introduction with fixture data, see the
[perfcheck CLI case study](https://geoder101.github.io/perfcheck/tutorials/performance-verification-case-study.html).

## Stop, troubleshoot, and maintain

Stop and remove the containers while keeping the Prometheus volume and artifacts:

```bash
uv run --locked python -m runner down
```

If startup fails, check whether another service owns one of the loopback ports,
then run `podman compose ps` and `podman compose logs catalog prometheus k6` from
`demo/`. Rerun `init` after changing an image or the load script. Do not remove
the Prometheus volume to diagnose missing data; first check targets and compare
the manifest's UTC windows to actual traffic. If you explicitly want to discard
all saved scrape history, run `podman compose down -v` from `demo/` instead of
the runner's `down` command. Neither command deletes `demo/out/`.

If you interrupt an experiment, its output directory may contain only partial
evidence. Run `init` before trying again to replace the k6 container and stop any
load process left behind by an interrupted Compose command.

| Symptom | First checks |
| --- | --- |
| `NO VERDICT` or a nonzero run status | Read `manifest.json` and the referenced k6 log; operational failures are not regression verdicts |
| Missing or ineligible latency points | Check Prometheus targets, actual traffic, and the recorded time window; a short smoke window is intentionally ineligible |
| Dropped k6 iterations | Inspect virtual-user exhaustion and host CPU load; offered rate can exceed achieved throughput even when k6 exits successfully |
| An unexpected control verdict | Read the comparison reason and repeat on an otherwise idle host; two runs per side provide limited evidence |
| Source or configuration edits do not appear | Rerun `init`; application, load script, and observability configuration are baked into images |

## Development checks

Run the demo's checks independently, from `demo/`:

```bash
uv lock --check
uv --directory app lock --check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked basedpyright
uv run --locked perfcheck policy check --input policies/demo-policy.json
```

Or run `just check` from `demo/` to perform all of the above.

From the repository root, `just demo-check` delegates to this same gate. It runs
inside `just check`, `just fast-check`, and `just check-dev`, so CI checks the demo
on Linux, macOS, and Windows. Dependencies are synchronized from `demo/uv.lock`
into the demo's own environment as needed; the root environment is separate.
This gate needs no containers or running services. Live stack experiments remain
Linux-oriented and must be run separately using the quick-start commands.
