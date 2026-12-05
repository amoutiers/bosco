# Bosco

Universal, stack-agnostic specification and multi-agent delivery plugin for **Antigravity**, **Claude Code**, and **Codex**.

Bosco combines colocated typed CUE specifications (`*.policy.cue`, `*.feature.cue`, `*.domain.cue`, `*.contract.cue`, `*.data.cue`, `*.ui.cue`, `*.ops.cue`), executable inherited `#constraints`, structural anti-spaghetti budgets, and 8 specialized roles (`lead`, `challenger`, `domain`, `adapters`, `client`, `ui`, `ops`, `verifier`) using `model: inherit`.

## Prerequisites

- Python 3.10+
- [CUE CLI](https://cuelang.org/) (`brew install cue`)

## Skills

- **`/bosco:frame`**: Turn a raw functional need into clarified, zero-ambiguity colocated CUE specs (`*.feature.cue`, `*.contract.cue`, `*.ui.cue`) ready for a single Go/No-Go checkpoint.
- **`/bosco:build`**: Execute multi-wave implementation or targeted remediation from approved CUE specs through independent `verifier` audit.
- **`/bosco:audit`**: Bootstrap `.agents/bosco.policy.cue`, migrate an existing module to colocated CUE specs, or run strict compliance and anti-spaghetti audits (`bosco-validate --strict --check-unowned`).

## Install Across Harnesses

```sh
python3 scripts/install.py
```

This generates harness-specific agents from `roles/*.md` and installs:
- **CLI**: `~/.local/bin/bosco-validate`
- **Antigravity**: `~/.gemini/config/plugins/bosco/`
- **Claude Code**: `bosco@bosco` plugin (validated via `claude plugin validate --strict`)
- **Codex**: `bosco@bosco` plugin + `~/.codex/agents/*.toml`

## Tests

```sh
python3 scripts/test_validate_specs.py
```
