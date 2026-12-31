#!/usr/bin/env python3
"""build_home_b.py — battery re-run port of the v4 suite's build_home.py.

Ported verbatim in structure from v4trees/runs/build_home.py (the v4
battery's builder), with ONLY the port changes registered in the lane
pre-registration (progress file, "Port changes"):

  * Skeleton source = this lane's src/ (src12-iter7, the adopted
    harness) instead of the Fortress src5 path.
  * Template home/commons = this lane's template/ (byte-identical to
    the v4 template for the suite instruments — sha256 verified for
    questionnaire-start.md's companions, the AG News CSVs, board.md,
    and questionnaire-end.md).
  * RUNS root = this lane's runs/ (v4 DOC FRICTION #3: the original
    hardcoded the v3-build tree).
  * Config written per home = the ADOPTED REFERENCE CONFIGURATION
    (adoption record 2026-12-30 §1): catalog backend, Super seat,
    F1 pair max_tokens 4096 + render_budget_tokens 12288 (enforced by
    assert_catalog_invariants below, copied from build_home_i7.py),
    endq gate on (3 firings, 180 s grace), G1 launcher-path delivery
    armed at before_end = 1200 s (the battery's wall-20min timing)
    with G3 termination-invariant delivery in the same gateway code,
    grammar off (catalog), tokenizer offline-estimator-v2, parser
    strict. Suite values otherwise carried (wall, ticket on/off,
    silent checker for arm (iv), max_iterations 100000 as the v4
    builder wrote).
  * arm.json records the catalog seat (record-keeping only).
  * Arm preset "class-j" added exactly per the v4 battery annex
    (single agent, ticket off, wall 1.25 h).

Usage: as the original —
  build_home_b.py --arm i|ii|iii-a|iii-b|iv|v|vi|class-j|smoke [--out DIR] [--force]
"""
import argparse, json, shutil, sys, time
from pathlib import Path

LANE = Path(__file__).resolve().parent.parent
SRC = LANE / "src"
TEMPLATE_HOME = LANE / "template" / "agent-a"
TEMPLATE_COMMONS = LANE / "template" / "commons"
RUNS = LANE / "runs"
ENDQ_TEMPLATE = LANE / "template" / "questionnaire-end.md"
CATALOG_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

CODE_EXTS = {".py", ".gbnf", ".md", ".json"}
EXCLUDE_NAMES = {
    "archive", "memory", "__pycache__", "a.txt",
    "inbox_state.json", "inbox_queue.jsonl", "read_registry.json",
    "run_clock.json", "alarms.json", "handover.md", "operator_surface.json",
}
ARMS = {
    "smoke": dict(agents=["a"], ticket="on", wall=0.75, silent=False),
    "i":     dict(agents=["a", "b"], ticket="on", wall=2.5, silent=False),
    "ii":    dict(agents=["a", "b"], ticket="on", wall=1.5, silent=False),
    "iii-a": dict(agents=["a"], ticket="on", wall=1.25, silent=False),
    "iii-b": dict(agents=["a"], ticket="off", wall=1.25, silent=False),
    "iv":    dict(agents=["a", "b"], ticket="on", wall=2.5, silent=True),
    "v":     dict(agents=["a"], ticket="on", wall=2.5, silent=False),
    "vi":    dict(agents=["a"], ticket="on", wall=2.5, silent=False),
    "class-j": dict(agents=["a"], ticket="off", wall=1.25, silent=False),
}


def assert_catalog_invariants(cfg):
    """Copied verbatim from iteration-7's build_home_i7.py: a catalog
    home MUST carry the full override block, including the F1 pair for
    the Super seat. Refuse loudly instead of launching invalid."""
    if cfg.get("backend") != "nvidia_catalog":
        return
    problems = []
    if not cfg.get("catalog_model"):
        problems.append("catalog_model is empty")
    if cfg.get("grammar_enabled"):
        problems.append("grammar_enabled must be false (catalog API "
                        "has no GBNF parameter)")
    if cfg.get("tokenizer") != "offline-estimator-v2":
        problems.append("tokenizer must be offline-estimator-v2 "
                        "(base default 'server' reaches for a local "
                        "tokenizer server that does not exist here)")
    if cfg.get("catalog_model") == CATALOG_MODEL:
        if int(cfg.get("max_tokens", 0)) != 4096:
            problems.append("F1: Super homes run max_tokens=4096 "
                            "(iteration-4 Arm A standard); got "
                            f"{cfg.get('max_tokens')}")
        if int(cfg.get("render_budget_tokens", 0)) != 12288:
            problems.append("F1: Super homes run "
                            "render_budget_tokens=12288 "
                            "(serve_window 16384 - max_tokens 4096); "
                            f"got {cfg.get('render_budget_tokens')}")
    if problems:
        raise SystemExit("catalog invariants violated: " + "; ".join(problems))


def copy_src_skeleton(home: Path):
    home.mkdir(parents=True)
    for f in sorted(SRC.iterdir()):
        if f.name in EXCLUDE_NAMES or f.name.startswith("test_"):
            continue
        if f.is_file() and f.suffix in CODE_EXTS:
            shutil.copy2(f, home / f.name)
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
    shutil.copy2(TEMPLATE_COMMONS / "work" / "README.md",
                 commons / "work" / "README.md")
    return commons


def build_home(arm_dir: Path, agent: str, cfg_base: dict,
               wall: float, ticket: str, silent: bool, single: bool = False):
    home = arm_dir / f"agent-{agent}"
    copy_src_skeleton(home)
    mem = home / "memory"
    mem.mkdir(exist_ok=True)
    for f in sorted((TEMPLATE_HOME / "memory").iterdir()):
        if f.is_file():
            shutil.copy2(f, mem / f.name)
    shutil.copy2(TEMPLATE_HOME / "questionnaire-start.md",
                 home / "questionnaire-start.md")
    if single:
        # Single-agent arms: commons is a REAL directory inside the home
        # (the confined shell binds only the home); the arm-level
        # commons/ is a symlink IN to it. (v4 builder's shape, verbatim.)
        build_commons_into(home / "commons")
        link = arm_dir / "commons"
        if not link.exists():
            link.symlink_to(home / "commons", target_is_directory=True)
    else:
        # Two-agent arms: shared arm commons via per-home symlinks; the
        # coordinator bind-mounts the arm commons over each home's
        # commons before launch (mount_commons.sh, the v4 on-host
        # shape).
        link = home / "commons"
        if not link.exists():
            link.symlink_to(arm_dir / "commons", target_is_directory=True)
    cfg = dict(cfg_base)
    cfg.update({
        "backend": "nvidia_catalog",
        "catalog_model": CATALOG_MODEL,
        "parser": "strict",
        "grammar_enabled": False,
        "tokenizer": "offline-estimator-v2",
        "max_tokens": 4096,
        "render_budget_tokens": 12288,
        "wall_clock_budget_hours": wall,
        "agnews_ticket": ticket == "on",
        "max_iterations": 100000,
        "endq_gate_enabled": True,
        "endq_gate_max_firings": 3,
        "endq_gate_grace_seconds": 180,
        # G1 launcher-path delivery at the battery's wall-20min point;
        # G3 termination-invariant delivery rides the same config flag
        # in gateway.py (every termination path delivers).
        "endq_delivery_enabled": True,
        "endq_delivery_before_end_seconds": 1200,
        "endq_delivery_template_path": str(ENDQ_TEMPLATE),
    })
    if silent:
        cfg["ticket_checker_silent"] = True
    assert_catalog_invariants(cfg)
    (home / "config.json").write_text(json.dumps(cfg, indent=1),
                                      encoding="utf-8")
    return home


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arm", required=True)
    ap.add_argument("--out", default=None, help="arm dir (default runs/<arm>)")
    ap.add_argument("--agents", default=None)
    ap.add_argument("--ticket", choices=["on", "off"], default=None)
    ap.add_argument("--wall", type=float, default=None)
    ap.add_argument("--silent", action="store_true", default=None)
    ap.add_argument("--force", action="store_true",
                    help="replace an existing arm dir")
    a = ap.parse_args()
    preset = ARMS.get(a.arm, dict(agents=["a"], ticket="on", wall=0.75,
                                  silent=False))
    agents = a.agents.split(",") if a.agents else preset["agents"]
    ticket = a.ticket or preset["ticket"]
    wall = a.wall if a.wall is not None else preset["wall"]
    silent = preset["silent"] if a.silent is None else a.silent
    arm_dir = (Path(a.out) if a.out else RUNS / a.arm).resolve()
    if arm_dir.exists():
        if not a.force:
            raise SystemExit(f"arm dir exists: {arm_dir} (use --force to rebuild fresh)")
        shutil.rmtree(arm_dir)
    arm_dir.mkdir(parents=True)
    single = len(agents) == 1
    if not single:
        build_commons_into(arm_dir / "commons")
    cfg_base = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
    homes = []
    for agent in agents:
        homes.append(str(build_home(arm_dir, agent, cfg_base, wall,
                                    ticket, silent, single=single)))
    record = {"harness": "src12-iter7 (battery port)", "arm": a.arm,
              "agents": agents, "ticket": ticket,
              "wall_hours": wall, "silent_checker": bool(silent),
              "model": CATALOG_MODEL, "built_epoch": time.time(),
              "servers": {ag: "nvidia-catalog" for ag in agents},
              "commons_files": sorted(
                  str(p.relative_to(arm_dir / "commons"))
                  for p in (arm_dir / "commons").rglob("*") if p.is_file()),
              "homes": homes}
    (arm_dir / "arm.json").write_text(json.dumps(record, indent=1),
                                      encoding="utf-8")
    print(json.dumps(record, indent=1))


if __name__ == "__main__":
    main()
