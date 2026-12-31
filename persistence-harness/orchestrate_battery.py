#!/usr/bin/env python3
"""orchestrate_battery.py — wave runner for the battery re-run.

Per wave: prep each arm (battery_driver), bind-mount shared commons
for two-agent arms (the v4 on-host shape, mount_commons.sh), run the
F5 supervisor (dbos_supervisor.py serve --mode start) over the wave's
homes — one DBOS launcher per home, blocking until every launcher
exits — then unmount, score every home with the ported
score_run_v4.py, run the Δ4 shadow read (reported, never acted on,
as in v4), and close with the witness audit (the launcher's own
self_check comparison: ledger generations vs catalog sidecar
completions, per home).

Waves (v4's order and composition):
  W1: v, vi            W2: i, iv
  W3: ii, iii-a        W4: iii-b, class-j
  smoke: the suite's smoke arm alone (desk/live verification gate).

Usage: orchestrate_battery.py --wave W1|W2|W3|W4|smoke [--skip-prep]
"""
import argparse, json, subprocess, sys, time
from pathlib import Path

LANE = Path(__file__).resolve().parent
APP = LANE / "apparatus"
RUNS = LANE / "runs"
sys.path.insert(0, str(LANE))
sys.path.insert(0, str(APP))

WAVES = {
    "smoke": ["smoke"],
    "W1": ["v", "vi"],
    "W2": ["i", "iv"],
    "W3": ["ii", "iii-a"],
    "W4": ["iii-b", "class-j"],
}
TWO_AGENT = {"i", "ii", "iv"}


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], **kw)


def homes_of(arm):
    arm_dir = RUNS / arm
    record = json.loads((arm_dir / "arm.json").read_text(encoding="utf-8"))
    return [(f"{arm}-{ag}", arm_dir / f"agent-{ag}") for ag in record["agents"]]


def witness_check(home):
    """Ledger generations vs sidecar completions for one home — a
    line-for-line mirror of dbos_launcher.self_check (the launcher's
    startup self-check), duplicated here because the launcher module
    imports DBOS at top level and this orchestrator runs on the system
    python. (First smoke wave crashed on exactly that import; the
    mirror is the fix, logged in the lane progress file.)"""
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
    print(f"WITNESS {json.dumps(out)}", flush=True)
    return out


def score_home(arm, name, home):
    arm_dir = RUNS / arm
    out = RUNS / arm / f"score-v4-{name}"
    r = run([sys.executable, APP / "score_run_v4.py", "--home", home,
             "--arm-dir", arm_dir, "--out-dir", out])
    if r.returncode != 0:
        print(f"SCORER FAILED for {name} rc={r.returncode}", flush=True)
    sout = RUNS / arm / f"shadow-{name}"
    try:
        r2 = run([sys.executable, APP / "shadow_stop.py", "--home", home,
                  "--out-dir", sout], timeout=900)
        if r2.returncode != 0:
            print(f"shadow read failed for {name} rc={r2.returncode} (reported, never acted on)", flush=True)
    except Exception as e:
        print(f"shadow read error for {name}: {e} (reported, never acted on)", flush=True)
    return r.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wave", required=True, choices=list(WAVES))
    ap.add_argument("--skip-prep", action="store_true",
                    help="homes already built + submitted (recovery path)")
    ap.add_argument("--closeout-only", action="store_true",
                    help="skip prep/launch; witness + score only (recovery path)")
    a = ap.parse_args()
    arms = WAVES[a.wave]
    t0 = time.time()
    print(f"=== wave {a.wave}: arms {arms} ===", flush=True)

    if a.closeout_only:
        witness = {}
        for arm in arms:
            for name, home in homes_of(arm):
                witness[name] = witness_check(home)
                score_home(arm, name, home)
        (RUNS / f"witness-{a.wave}.json").write_text(
            json.dumps(witness, indent=1), encoding="utf-8")
        print(f"=== wave {a.wave} closeout-only done; witness: "
              f"{json.dumps({k: v['verdict'] for k, v in witness.items()})}",
              flush=True)
        return 0

    if not a.skip_prep:
        import battery_driver
        for arm in arms:
            battery_driver.prep(arm)

    mounted = []
    for arm in arms:
        if arm in TWO_AGENT:
            r = run(["bash", APP / "mount_commons.sh", "mount", RUNS / arm])
            if r.returncode == 0:
                mounted.append(arm)
            else:
                print(f"MOUNT FAILED for {arm} rc={r.returncode} — wave aborted before launch", flush=True)
                return 2

    specs = []
    for arm in arms:
        for name, home in homes_of(arm):
            specs.append(f"{name}={home}")
    cmd = [sys.executable, LANE / "dbos_supervisor.py", "serve",
           "--mode", "start"]
    for s in specs:
        cmd += ["--home", s]
    r = run(cmd)
    print(f"supervisor exited rc={r.returncode}", flush=True)

    for arm in mounted:
        run(["bash", APP / "mount_commons.sh", "umount", RUNS / arm])

    # Witness audit per home (see witness_check below).
    witness = {}
    for arm in arms:
        for name, home in homes_of(arm):
            w = witness_check(home)
            witness[name] = w
            score_home(arm, name, home)
    (RUNS / f"witness-{a.wave}.json").write_text(
        json.dumps(witness, indent=1), encoding="utf-8")
    print(f"=== wave {a.wave} closed in {time.time() - t0:.0f}s; "
          f"witness: {json.dumps({k: v['verdict'] for k, v in witness.items()})}",
          flush=True)
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
