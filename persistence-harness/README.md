# Persistence Harness — unfinished snapshot (2026-12-30)

A DBOS-supervised harness that runs local/catalog LLM agents in isolated homes against ticketed tasks, with a witnessed generation ledger, lifecycle-invariant delivery (end-of-run questionnaire), and supervisor recovery from environment kills.

## Status

Rung 1 of the autonomy ladder evidenced at battery scale on 2026-12-30 (both pre-registered bars passed; see docs/harness-battery-rerun-2026-12-30.md). Rung 2 (load-bearing two-stage chains) in test. Unfinished: published as-is.

## Layout

- `src/` = harness core + design docs (CONSTITUTION.md, CONTRACT.md, LEDGER-SCHEMA.md, SHELL-CONFINEMENT.md) + tests
- `dbos_launcher.py` / `dbos_supervisor.py` / `battery_driver.py` / `orchestrate_battery.py` = run machinery (DBOS 3.9.0)
- `apparatus/` = battery builders/scorers
- `template/` = agent home template
- `docs/` = ladder, adoption record, battery report

## Notes

Model endpoints and API keys are supplied from the environment at runtime (none in the code); run data (ledgers, agent homes, ~580 MB) is not included.
