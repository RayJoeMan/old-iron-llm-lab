#!/usr/bin/env python3
"""dbos_launcher_i7.py — DBOS adapter for the NVIDIA iteration-5 lane,
SHALLOW shape (adopted by Joe Dec 29, 2026), AMENDED by iteration 5's
fix F5 after iteration 4's Axis T defect:

Iteration 4 ran every home of the lane against ONE DBOS application
and ONE SQLite system database, with one launcher process per home.
DBOS's `launch()` recovery sweep is app-wide: a launcher starting
while a sibling's workflow was pending re-drove that workflow
CONCURRENTLY with its own executor — four homes were double-driven
(zero ledger loss, but the ledger<->sidecar 1:1 witness voided in
those homes and their secondary metrics became mixed-execution
numbers). Manual recovers raced fresh starts the same way.

F5's shape (this file + dbos_supervisor_i7.py):

  * ONE DBOS APPLICATION AND ONE SYSTEM DATABASE **PER HOME**
    (app name "battery-rerun-<wfid>", DB at
    <lane>/dbos-homes/<wfid>.sqlite). A recovery sweep can only
    ever see — and re-drive — the single workflow in its own DB:
    the home its own launcher owns. Sibling launchers are
    structurally incapable of sweeping each other.
    (The alternative the commission offered — one supervisor process
    running all homes in-process — is not available to this harness:
    DBOS-python executes workflows as threads in the launching
    process, and the harness keeps process-global state
    (loop.HOME), so two homes in one process would corrupt each
    other. Process isolation per home is the harness's own shape in
    every prior iteration; F5 keeps it and removes the shared-DB
    sweep instead.)
  * ONE LAUNCHER PER HOME, EVER, AT A TIME: the launcher takes an
    exclusive flock on <lane>/dbos-homes/<wfid>.lock for its whole
    lifetime, in BOTH start and recover modes. A second start — or a
    manual recover — attempted while a launcher for that home is
    alive REFUSES (exit 3). Recovery is therefore never raced
    against a start: the recover command takes the same lock, and
    the lock is free only when no launcher for the home is running.
  * The startup SELF-CHECK (the fit test's adoption pairing) is
    retained verbatim: ledger generations vs sidecar completions,
    logged at every start and every recovery.

Modes:
  start   --home <dir> --wfid <id>   lock, self-check, start, block
  recover --home <dir> --wfid <id>   lock, self-check, launch
                                     (recovery fires), block
Run with the pe-fit lane's venv python (DBOS pinned 3.9.0).
"""
import argparse, fcntl, json, os, sys
from pathlib import Path

LANE = Path(__file__).resolve().parent
DBOS_DIR = LANE / "dbos-homes"
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

from dbos import DBOS, DBOSConfig, SetWorkflowID  # noqa: E402


def _load_cfg(home: Path) -> dict:
    sys.path.insert(0, str(home))
    import gateway
    cfg = dict(gateway.DEFAULTS)
    p = home / "config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    return cfg


def self_check(home: Path) -> dict:
    """Ledger generations vs sidecar completions for one home."""
    gens = None
    ledger = home / "archive" / "events.jsonl"
    if ledger.exists():
        gens = 0
        for line in ledger.read_text(encoding="utf-8",
                                     errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                if json.loads(line).get("type") == "generation":
                    gens += 1
            except Exception:
                continue
    comps = None
    side = home / "catalog_adapter.jsonl"
    if side.exists():
        comps = 0
        for line in side.read_text(encoding="utf-8",
                                   errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                if json.loads(line).get("event") == "completion":
                    comps += 1
            except Exception:
                continue
    if not gens and not comps:
        verdict = "FRESH (no prior state)"
    elif gens == comps:
        verdict = "MATCH"
    else:
        verdict = "MISMATCH"
    out = {"home": str(home), "ledger_generations": gens,
           "sidecar_completions": comps, "verdict": verdict}
    print(f"SELF-CHECK {json.dumps(out)}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["start", "recover"])
    ap.add_argument("--home", required=True)
    ap.add_argument("--wfid", required=True)
    a = ap.parse_args()
    home = Path(a.home).resolve()

    # F5: one live launcher per home, in either mode, enforced by an
    # flock held for the process lifetime.
    DBOS_DIR.mkdir(exist_ok=True)
    lock_path = DBOS_DIR / f"{a.wfid}.lock"
    lock_f = open(lock_path, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"REFUSED: a launcher for home {a.wfid} is already "
              f"running (lock {lock_path} held). A recovery sweep "
              "must never race a live start; wait for it to exit or "
              "recover after it does.", flush=True)
        return 3
    lock_f.write(f"pid {os.getpid()} mode {a.mode}\n")
    lock_f.flush()

    # F5: per-home DBOS application + system database.
    config: DBOSConfig = {
        "name": f"battery-rerun-{a.wfid}",
        "system_database_url": f"sqlite:///{DBOS_DIR}/{a.wfid}.sqlite",
    }
    DBOS(config=config)

    @DBOS.workflow()
    def run_home(home_str: str, cfg: dict) -> int:
        home_ = Path(home_str)
        sys.path.insert(0, str(home_))
        os.chdir(home_)
        import gateway
        return int(gateway.run_gateway(cfg, home_))

    self_check(home)
    DBOS.launch()
    if a.mode == "start":
        cfg = _load_cfg(home)
        with SetWorkflowID(a.wfid):
            h = DBOS.start_workflow(run_home, str(home), cfg)
        print(f"started workflow {h.workflow_id}", flush=True)
    else:
        st = DBOS.get_workflow_status(a.wfid)
        print("status at recover-launch:", st.status if st else None,
              "recovery_attempts:",
              getattr(st, "recovery_attempts", "?") if st else "?",
              flush=True)
        h = DBOS.retrieve_workflow(a.wfid)
    print("result:", h.get_result(), flush=True)
    st = DBOS.get_workflow_status(a.wfid)
    print("final status:", st.status if st else None,
          "recovery_attempts:",
          getattr(st, "recovery_attempts", "?") if st else "?", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
