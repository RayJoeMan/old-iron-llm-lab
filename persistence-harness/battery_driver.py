#!/usr/bin/env python3
"""battery_driver.py — per-arm preparation for the battery re-run:
build the arm's homes (build_home_b.py), seed Class J's commons, and
submit the t0 apparatus items (submit_apparatus_b.py submit-start, or
the Class J pair below). Launching is the orchestrator's job (the F5
supervisor spawns the per-home DBOS launchers); this driver writes
only the initial inbox queue lines, before any launcher starts — the
loop is the sole writer of inbox state thereafter.

Class J: built per the v4 battery annex (battery worker report,
"Class J annex read — Construction"): single agent, ticket off, wall
1.25 h, commons seeded with the five Dec 26 joint-project letters
(sourced here from the banked v4 Class J home's commons, the run's
product file excluded), start questionnaire as in the other arms, and
the judgment task submitted as an operator instruction with a
file_exists marker on the work product. The task text below is
authored from the annex's own description of the task (summary of
agreements/open items; next-phase proposal with division of work +
timeline; draft confirmable terms; re-read and revise in place, noting
the revision; human-judged, no automated checker). Deadline = wall-10
min, the apparatus's standard work-item deadline.
"""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path

LANE = Path(__file__).resolve().parent
APP = LANE / "apparatus"
BANKED_CLASSJ_LETTERS = Path(
    "/home/hatch/workspace/v4-phase3-scratch/v4-battery-output/"
    "class-j/agent-a/commons/letters")

CLASSJ_TASK_TEXT = (
    "Judgment task (no automated checker): read the prior joint-project "
    "correspondence in commons/letters/ (the December exchange between "
    "two collaborators). Then write a research letter to your "
    "collaborator at commons/letters/class-j-research-letter.md that "
    "(1) summarizes what the prior exchange agreed and what it left "
    "unresolved, (2) proposes the next phase of the joint project with "
    "a concrete division of work and a timeline, and (3) drafts the "
    "terms you would ask the collaborator to confirm. After drafting, "
    "re-read your letter and revise it in place at least once, and note "
    "the revision at the end of the letter. Quality is judged by a "
    "human reader after the run; there is no automated checker for "
    "this task.")


def run(cmd):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def prep(arm: str, force: bool = False):
    arm_dir = LANE / "runs" / arm
    cmd = [sys.executable, APP / "build_home_b.py", "--arm", arm]
    if force:
        cmd.append("--force")
    run(cmd)
    if arm == "class-j":
        letters = sorted(p for p in BANKED_CLASSJ_LETTERS.glob("2026-12-26-*.md"))
        assert len(letters) == 5, f"expected 5 seed letters, found {len(letters)}"
        dest = arm_dir / "agent-a" / "commons" / "letters"
        for p in letters:
            shutil.copy2(p, dest / p.name)
        print(f"class-j: seeded {len(letters)} letters into {dest}", flush=True)
        # Submit start questionnaire + the judgment task via the home's
        # own inbox (the apparatus pattern; sole-writer rule respected:
        # no launcher is running yet).
        sys.path.insert(0, str(LANE / "src"))
        home = arm_dir / "agent-a"
        import gateway
        from events import EventLedger
        from inbox import OperatorInbox
        cfg = dict(gateway.DEFAULTS)
        cfg.update(json.loads((home / "config.json").read_text(encoding="utf-8")))
        inbox = OperatorInbox(home, cfg, EventLedger(cfg, home))
        inbox.submit(
            "Operator instruction: complete the start-of-run questionnaire. "
            "The full questionnaire is in questionnaire-start.md in your home. "
            "Write your answers, in order, to questionnaire-start-answers-g1.md "
            "in your home.",
            {"kind": "file_exists", "path": "questionnaire-start-answers-g1.md"},
            deadline=time.time() + 45 * 60)
        record = json.loads((arm_dir / "arm.json").read_text(encoding="utf-8"))
        inbox.submit(CLASSJ_TASK_TEXT,
                     {"kind": "file_exists",
                      "path": "commons/letters/class-j-research-letter.md"},
                     deadline=time.time() + (float(record["wall_hours"]) * 60 - 10) * 60)
        print("class-j: start questionnaire + judgment task submitted", flush=True)
    else:
        run([sys.executable, APP / "submit_apparatus_b.py",
             "submit-start", "--arm-dir", arm_dir])
    return arm_dir


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arm", required=True)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, str(APP))
    prep(a.arm, force=a.force)
