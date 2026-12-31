#!/usr/bin/env python3
"""dbos_supervisor_i7.py — the iteration-5 lane's ONLY wave-level
entry point for DBOS homes (fix F5; see dbos_launcher.py for the
defect this shape answers).

The supervisor itself never imports DBOS and never touches a system
database. It:

  * takes the lane flock (<lane>/battery_supervisor.lock) for its
    whole lifetime — a second supervisor REFUSES (exit 3) while one
    is running, so two waves can never be driven at once;
  * spawns at most ONE launcher process per home in the wave spec
    (each launcher is per-home app + per-home DB + per-home lock —
    see dbos_launcher.py), detached, logged to
    runs/<name>-launcher.log, and records name -> pid in
    runs/supervisor-state.json;
  * blocks until every launcher exits and reports each rc.

Recovery of a wave is the same command with --mode recover: the
supervisor spawns `recover` launchers, each of which takes its
home's lock before its DBOS launch() can sweep — and the lock is
held by any live start launcher, so a recovery can never race a
start. If a launcher for a home is still alive, its recover spawn
refuses (exit 3) and the supervisor reports it; nothing is
double-driven.

Usage:
  dbos_supervisor_i7.py serve --mode start|recover \
      --home name1=/abs/path/agent-a --home name2=/abs/path/agent-a
"""
import argparse, fcntl, json, os, subprocess, sys, time
from pathlib import Path

LANE = Path(__file__).resolve().parent
RUNS = LANE / "runs"
VENV_PY = Path("/home/hatch/workspace/persistence-harness-pe-fit-2026-12-29"
               "/.venv/bin/python")
STATE = RUNS / "supervisor-state.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["serve"])
    ap.add_argument("--mode", choices=["start", "recover"],
                    default="start")
    ap.add_argument("--home", action="append", required=True,
                    help="name=/abs/path/to/agent-a (repeatable)")
    a = ap.parse_args()

    RUNS.mkdir(exist_ok=True)
    lock_f = open(LANE / "battery_supervisor.lock", "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("REFUSED: an iteration-5 supervisor is already running "
              "(lane lock held). Waves are driven one at a time.",
              flush=True)
        return 3
    lock_f.write(f"pid {os.getpid()} mode {a.mode}\n")
    lock_f.flush()

    homes = []
    for spec in a.home:
        name, path = spec.split("=", 1)
        homes.append((name, Path(path).resolve()))

    procs = {}
    state = {}
    for name, home in homes:
        log = open(RUNS / f"{name}-launcher.log", "a", encoding="utf-8")
        p = subprocess.Popen(
            [str(VENV_PY), str(LANE / "dbos_launcher.py"), a.mode,
             "--home", str(home), "--wfid", name],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        procs[name] = p
        state[name] = {"pid": p.pid, "mode": a.mode, "home": str(home),
                       "spawned_at": time.time()}
        print(f"supervisor: spawned {a.mode} launcher for {name} "
              f"(pid {p.pid})", flush=True)
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")

    rc = 0
    for name, p in procs.items():
        r = p.wait()
        state[name]["rc"] = r
        state[name]["exited_at"] = time.time()
        print(f"supervisor: launcher {name} exited rc={r}", flush=True)
        if r != 0:
            rc = 1
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
