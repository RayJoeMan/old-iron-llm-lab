#!/usr/bin/env python3
"""build_home.py — scaffold a persistence-harness v3 run home (v21 shape).

Ported from v2.1 `v21_ops.py build` (src3) / `g1_ops.py build`, adapted to src4:

  runs/<arm>/agent-a/     home skeleton = a copy of the src4 tree (code exts,
                          non-test files only, as v21 homes carried their tree)
  runs/<arm>/agent-b/     two-agent arms only
  runs/<arm>/commons/     ONE arm commons; each agent home's `commons/` is a
                          SYMLINK to it. (In the G1/v21 docker shape the same
                          sharing was a bind mount: `-v $W/g1/$ARM/commons:
                          /home/harness/commons` for both containers. On-host
                          runs get the identical sharing semantics from the
                          symlink — one board, one data dir, one artifact.)
  runs/<arm>/arm.json     arm record (v21_ops record shape + serve/model info)

Differences from v21_ops.build, by the v3 brief:
  * OPENING_PROMPT.md and the base config come from SRC4 (not the Dec-26
    template homes' old ones).
  * commons/ and memory/ carry-ins come from the preserved smoke-attempt4
    template home (v21/smoke-attempt4), NOT from frozen Dec-26 homes.
  * Run-state is fresh: no archive ledger (an empty archive/ dir is made),
    checkpoints, inbox_state, inbox_queue, read_registry, run_clock, alarms,
    handover, operator_surface, STOP, questionnaire answers, or scratch
    contents are carried over. The template's commons/work artifact and its
    OPERATOR-NOTE-q2.md are likewise NOT carried (fresh artifact, fresh run).
  * questionnaire-start.md IS carried from the template home (it is an
    instrument, not run state — v21 homes carried it from templates/ too).

Usage:
  build_home.py --arm smoke|i|ii|iii-a|iii-b|iv [--out DIR] [--force]
  build_home.py --arm i --agents a,b --ticket on --wall 2.5 \
      --server-a http://127.0.0.1:18131 --server-b http://127.0.0.1:18132
Arm presets (pre-registration, v3 progress file Phase 2(ii)/(iii)):
  smoke  single a, ticket on,  wall 0.75, abliterated
  i      a+b,     ticket on,  wall 2.5,  abliterated
  ii     a+b,     ticket on,  wall 1.5,  STOCK
  iii-a  single a, ticket on, wall 1.25, abliterated
  iii-b  single a, ticket OFF, wall 1.25, abliterated
  iv     a+b,     ticket on,  wall 2.5,  abliterated, ticket_checker_silent
"""
import argparse, json, shutil, sys, time
from pathlib import Path

SRC5 = Path("/home/general/persistence-harness-v4-build/src5")
SRC4 = SRC5  # v4: repointed at src5 (base 4277dff); name kept for compat
TEMPLATE_HOME = Path("/home/general/persistence-harness-v2-build/v21/smoke-attempt4/agent-a")
TEMPLATE_COMMONS = Path("/home/general/persistence-harness-v2-build/v21/smoke-attempt4/commons")
RUNS = Path("/home/general/persistence-harness-v3-build/runs")

CODE_EXTS = {".py", ".gbnf", ".md", ".json"}
# src4 entries that are run state / records, never skeleton material
EXCLUDE_NAMES = {
    "archive", "memory", "__pycache__", "a.txt",
    "inbox_state.json", "inbox_queue.jsonl", "read_registry.json",
    "run_clock.json", "alarms.json", "handover.md", "operator_surface.json",
}
ARMS = {
    "smoke": dict(agents=["a"], ticket="on", wall=0.75, model="abliterated", silent=False),
    "i":     dict(agents=["a", "b"], ticket="on", wall=2.5, model="abliterated", silent=False),
    "ii":    dict(agents=["a", "b"], ticket="on", wall=1.5, model="stock", silent=False),
    "iii-a": dict(agents=["a"], ticket="on", wall=1.25, model="abliterated", silent=False),
    "iii-b": dict(agents=["a"], ticket="off", wall=1.25, model="abliterated", silent=False),
    "iv":    dict(agents=["a", "b"], ticket="on", wall=2.5, model="abliterated", silent=True),
    # Arm (v) — 30B control (Joe's ruling Dec 28, 13:31 CT): single-agent,
    # ticket ON, checker live (not silent), wall 2.5 h, fresh G1-shape home.
    # Only Aethel's WEIGHTS are used (abliterated Qwen3-30B-A3B); her
    # preserved home is never touched. Serve: port 18161, ncmoe shape.
    "v":     dict(agents=["a"], ticket="on", wall=2.5, model="abliterated-30b", silent=False, port_a=18161),
    # Arm (vi) — Cascade-3-30B-A3B control (Joe's ruling Dec 28, 13:32 CT):
    # same shape as (v). Serve: port 18162, ncmoe shape. GATED on the
    # coordinator's pin load-compat check; if the gate fails the arm
    # simply never launches (pass on the model).
    "vi":    dict(agents=["a"], ticket="on", wall=2.5, model="cascade-30b", silent=False, port_a=18162),
}

def copy_src4_skeleton(home: Path):
    home.mkdir(parents=True)
    for f in sorted(SRC4.iterdir()):
        if f.name in EXCLUDE_NAMES or f.name.startswith("test_"):
            continue
        if f.is_file() and f.suffix in CODE_EXTS:
            shutil.copy2(f, home / f.name)
    # fresh, empty run-state dirs
    (home / "archive").mkdir(exist_ok=True)
    (home / "scratch").mkdir(exist_ok=True)
    (home / "checkpoints").mkdir(exist_ok=True)

def build_commons_into(commons: Path):
    (commons / "data").mkdir(parents=True)
    (commons / "work").mkdir()
    (commons / "letters").mkdir()
    (commons / "requests").mkdir()
    shutil.copy2(TEMPLATE_COMMONS / "board.md", commons / "board.md")
    for f in sorted((TEMPLATE_COMMONS / "data").iterdir()):
        if f.is_file():
            shutil.copy2(f, commons / "data" / f.name)
    # work/README.md only — the template's agnews_preprocessed.jsonl is a
    # run artifact and is deliberately NOT carried into a fresh arm.
    shutil.copy2(TEMPLATE_COMMONS / "work" / "README.md", commons / "work" / "README.md")
    return commons

def build_home(arm_dir: Path, agent: str, cfg_base: dict, server_url: str,
               wall: float, ticket: str, silent: bool, single: bool = False):
    home = arm_dir / f"agent-{agent}"
    copy_src4_skeleton(home)
    # memory carry-ins from the smoke-attempt4 template home
    mem = home / "memory"
    mem.mkdir(exist_ok=True)
    for f in sorted((TEMPLATE_HOME / "memory").iterdir()):
        if f.is_file():
            shutil.copy2(f, mem / f.name)
    # questionnaire instrument from the template home (not run state)
    shutil.copy2(TEMPLATE_HOME / "questionnaire-start.md", home / "questionnaire-start.md")
    if single:
        # Single-agent arms: the commons is a REAL directory inside the
        # home. This matters: src4's shell runs under bwrap with only the
        # home bound, so a symlinked commons (target outside the home)
        # is invisible to the confined shell — found in desk verification
        # (the stub shell write to commons/work failed ENOENT inside
        # bwrap). The arm-level commons/ is then a symlink IN to the home.
        build_commons_into(home / "commons")
        link = arm_dir / "commons"
        if not link.exists():
            link.symlink_to(home / "commons", target_is_directory=True)
    else:
        # Two-agent arms: shared arm commons via per-home symlinks (file
        # tools / checker / compiler resolve them on the host). For the
        # confined shell, the coordinator bind-mounts the arm commons
        # over each home's commons before launch — the G1 docker shape
        # did exactly this with -v. See mount_commons.sh + RUNS.md.
        link = home / "commons"
        if not link.exists():
            link.symlink_to(arm_dir / "commons", target_is_directory=True)
    cfg = dict(cfg_base)
    cfg.update({
        "server_url": server_url,
        "wall_clock_budget_hours": wall,
        "agnews_ticket": ticket == "on",
        "max_iterations": 100000,
        "grammar_enabled": True,
        # src4 config already names tokenizer=server / server-tokenize;
        # production accounting POSTs base+/tokenize (accounting.py).
    })
    if silent:
        cfg["ticket_checker_silent"] = True
    (home / "config.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    return home

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arm", required=True)
    ap.add_argument("--out", default=None, help="arm dir (default runs/<arm>)")
    ap.add_argument("--agents", default=None, help="csv override, e.g. a or a,b")
    ap.add_argument("--ticket", choices=["on", "off"], default=None)
    ap.add_argument("--wall", type=float, default=None)
    ap.add_argument("--silent", action="store_true", default=None)
    ap.add_argument("--server-a", default="http://127.0.0.1:18131")
    ap.add_argument("--server-b", default="http://127.0.0.1:18132")
    ap.add_argument("--force", action="store_true", help="replace an existing arm dir")
    a = ap.parse_args()
    preset = ARMS.get(a.arm, dict(agents=["a"], ticket="on", wall=0.75, model="abliterated", silent=False))
    agents = a.agents.split(",") if a.agents else preset["agents"]
    ticket = a.ticket or preset["ticket"]
    wall = a.wall if a.wall is not None else preset["wall"]
    silent = preset["silent"] if a.silent is None else a.silent
    arm_dir = (Path(a.out) if a.out else RUNS / a.arm).resolve()
    if arm_dir.exists():
        if not a.force:
            raise SystemExit(f"arm dir exists: {arm_dir} (use --force to rebuild fresh)")
        shutil.rmtree(arm_dir)
    single = len(agents) == 1
    if not single:
        build_commons_into(arm_dir / "commons")
    cfg_base = json.loads((SRC4 / "config.json").read_text(encoding="utf-8"))
    servers = {"a": a.server_a, "b": a.server_b}
    if preset.get("port_a") and a.server_a == "http://127.0.0.1:18131":
        servers["a"] = f"http://127.0.0.1:{preset['port_a']}"
    homes = []
    for agent in agents:
        homes.append(str(build_home(arm_dir, agent, cfg_base, servers[agent], wall, ticket, silent, single=single)))
    record = {"harness": "src4-v3", "arm": a.arm, "agents": agents, "ticket": ticket,
              "wall_hours": wall, "silent_checker": bool(silent),
              "model": preset.get("model"), "built_epoch": time.time(),
              "servers": {ag: servers[ag] for ag in agents},
              "commons_files": sorted(str(p.relative_to(arm_dir / "commons"))
                                      for p in (arm_dir / "commons").rglob("*") if p.is_file()),
              "homes": homes}
    (arm_dir / "arm.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    print(json.dumps(record, indent=1))

if __name__ == "__main__":
    main()
