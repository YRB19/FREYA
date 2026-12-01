# Fresh installation and dependency validation

FREYA supports CPython **3.10–3.14** on Linux and macOS. Service activation uses
launchd and requires macOS. Python 3.15 is not supported yet. Select a supported
interpreter explicitly if `python3` points at another version.

```sh
/opt/homebrew/bin/python3.14 -m venv .venv  # macOS Homebrew example
.venv/bin/python -m pip install '.[test]' -c deploy/constraints.txt
.venv/bin/python -m pip check
.venv/bin/python -m freya.doctor
.venv/bin/python -m pytest -q
```

On Linux, replace the first executable with an installed supported `python3`.
The package contains `freya`, without test fixtures or local state. It can be
installed as a wheel; CLI modules work outside the checkout. `main.py` and
`deploy/install.py` remain checkout/release entry points. Watchdog is the only
runtime package; pytest is a test extra. CI creates a new venv for every Linux /
macOS and Python 3.10–3.14 combination, checks the installed package outside the
checkout, runs pytest and all eight standalone suites, and prepares an isolated
PLAN_ONLY release without activation. No CI job needs secrets, Obsidian, or an
installed enforcer. The pinned runtime constraint is shared with deployment.

CI also runs the [isolated processing benchmark](processing-budgets.md) with
explicit p95 budgets. The foreground watcher accepts `--max-pending-paths`
(default 1024, range 1..10000); queue overflow is visible in reconciliation
summaries and recovered by the next successful scan.

## Configuration

Explicit CLI paths take precedence over environment defaults. Defaults preserve
the existing installation layout under the current user's home directory.

| Variable | Default / purpose |
| --- | --- |
| `FREYA_VAULT_ROOT` | `~/Developer/Developer` |
| `FREYA_DATA_DIR` | `~/.local/share/knowledge-system/freya` |
| `FREYA_STATE_DB` | `freya_state.sqlite3` within the data directory |
| `FREYA_ENFORCER_PATH` | `~/.local/share/knowledge-system/enforcer/enforcer.py` |
| `FREYA_MCP_URL` | `http://127.0.0.1:27200/mcp` |
| `OBSIDIAN_MCP_TOKEN` | Optional local secret; otherwise read the vault's `mcp-tools-istefox` plugin token |

Store credentials in local process/secret configuration, never tracked files or
command arguments. Configure an endpoint you trust. The external enforcer is
separately provisioned executable Python and remains authoritative for its own
vault, entity scopes and recovery location. Changing FREYA's vault does not
rewrite that enforcer's configuration or authorize new scopes. Configure and
review both together before any canonical execution.

```sh
.venv/bin/python -m freya.doctor --external
```

The default doctor checks Python and installed packages without external access.
`--external` additionally checks vault/enforcer presence and performs only MCP
initialization with a three-second timeout. It never imports the enforcer or
reads/writes canonical notes. Presence and initialization are not a complete
execution readiness check. Missing required checks return exit code 2 with
configuration guidance, without printing endpoints, credentials or server bodies.
Context retrieval works without these external dependencies; canonical execution
fails closed when they are absent. Installer activation still uses its explicit
`--root` and `--data-dir` options and renders them into the launch agent.

## Enforcer contract tests

Portable tests use the [frozen real enforcer contract](../tests/fixtures/README.md),
with vault/recovery roots confined to temporary storage. Runtime never falls back
to the test snapshot. Validate a locally installed revision independently:

```sh
FREYA_TEST_ENFORCER_PATH=/absolute/path/to/enforcer.py .venv/bin/python -m pytest -q
```

This opt-in imports that trusted file and overrides its roots in memory before
tests. It does not change the file, canonical notes, or production recovery
records. An isolated release check also requires no live state:

```sh
.venv/bin/python deploy/install.py --root /tmp/freya-empty-vault --data-dir /tmp/freya-release-check
```

Create the empty vault directory first; omit `--activate` to leave the service
unchanged. The installer runs its own temporary ingestion smoke test and requires
one plan, zero transactions and unchanged source text.

## Validation record — 1 December 2026

A clean Homebrew Python 3.14 venv installed the built wheel and test extra;
`pip check`, installed-package doctor from `/tmp`, **627 pytest tests**, all eight
standalone suites, and isolated release preparation passed. All 627 tests also
passed against the installed external enforcer using temporary roots. An older
local uv Python shim failed venv creation because its relocated interpreter
could not find `encodings`; the explicit Homebrew interpreter succeeded.

OpenCode review was attempted and returned `provider.quota` / HTTP 429, free
usage limit reached. Local diff review and normal Git verification are the
roadmap fallback. All ten hosted Linux/macOS × Python 3.10–3.14 jobs passed for
`a115c16`, including clean installation, pytest, standalone suites and isolated
release preparation: [CI evidence](https://github.com/YRB19/FREYA/actions/runs/46611624612).
