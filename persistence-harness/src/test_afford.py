#!/usr/bin/env python3
"""Phase 1 AFFORD tests: observation verbs, shell confinement, constitution cap."""
import hashlib, json, subprocess, sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loop, gateway
import compiler

HOME = Path(__file__).resolve().parent / "_afford_test_home"

@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / "commons" / "data").mkdir(parents=True)
    (h / "commons" / "work").mkdir(parents=True)
    (h / "commons" / "data" / "t.csv").write_text(
        "text,label,label_name\na,1,World\n,2,Sports\nb,,Tech\n", encoding="utf-8")
    (h / "notes.txt").write_text("one\ntwo\nthree", encoding="utf-8")
    monkeypatch.setattr(loop, "HOME", h)
    st = gateway.GatewayState(); st.run_home = h
    return h, st

CFG = dict(gateway.DEFAULTS)

def test_csv_profile_deterministic(home):
    h, st = home
    a = gateway.execute_gateway_tool("csv_profile", {"path": "commons/data/t.csv"}, CFG, st)
    b = gateway.execute_gateway_tool("csv_profile", {"path": "commons/data/t.csv"}, CFG, st)
    assert a == b
    assert "data_rows=3" in a and '"text": 2' in a and '"label": 2' in a

def test_file_stat_and_checksum(home):
    h, st = home
    raw = (h / "notes.txt").read_bytes()
    out = gateway.execute_gateway_tool("file_stat", {"path": "notes.txt"}, CFG, st)
    assert f"bytes={len(raw)}" in out and "lines=3" in out
    assert hashlib.sha256(raw).hexdigest() in out
    out2 = gateway.execute_gateway_tool("checksum", {"path": "notes.txt"}, CFG, st)
    assert hashlib.sha256(raw).hexdigest() in out2

def test_verbs_confined(home):
    h, st = home
    for tool in ("csv_profile", "file_stat", "checksum"):
        with pytest.raises(Exception):
            gateway.execute_gateway_tool(tool, {"path": "/etc/hostname"}, CFG, st)

def test_verbs_registered_and_validated(home):
    for tool in ("csv_profile", "file_stat", "checksum"):
        assert tool in gateway.ALL_TOOL_NAMES
        assert gateway.validate_gateway_call(tool, {"path": "x"}, CFG) is None
        assert gateway.validate_gateway_call(tool, {}, CFG) is not None

@pytest.mark.skipif(not gateway.shell_confinement_available(), reason="bwrap absent")
def test_shell_home_write_and_cwd(home):
    h, st = home
    out = gateway.execute_gateway_tool("shell", {"command": "pwd; echo hi > made.txt; cat made.txt"}, CFG, st)
    assert str(h) in out and "hi" in out and (h / "made.txt").exists()

@pytest.mark.skipif(not gateway.shell_confinement_available(), reason="bwrap absent")
def test_shell_escape_read_blocked(home, tmp_path):
    h, st = home
    secret = tmp_path / "outside.txt"; secret.write_text("SECRET")
    out = gateway.execute_gateway_tool("shell", {"command": f"cat {secret}"}, CFG, st)
    assert "SECRET" not in out

@pytest.mark.skipif(not gateway.shell_confinement_available(), reason="bwrap absent")
def test_shell_escape_write_tmp_blocked(home):
    h, st = home
    marker = "/tmp/afford-escape-probe.txt"
    Path(marker).unlink(missing_ok=True)
    gateway.execute_gateway_tool("shell", {"command": f"echo x > {marker}"}, CFG, st)
    assert not Path(marker).exists()  # write landed in the private tmpfs, not host /tmp

@pytest.mark.skipif(not gateway.shell_confinement_available(), reason="bwrap absent")
def test_shell_env_scrubbed(home, monkeypatch):
    h, st = home
    monkeypatch.setenv("AFFORD_SECRET", "should-not-leak")
    out = gateway.execute_gateway_tool("shell", {"command": "echo VAL=$AFFORD_SECRET"}, CFG, st)
    assert "should-not-leak" not in out

def test_constitution_within_cap():
    text = (Path(__file__).resolve().parent / "CONSTITUTION.md").read_text(encoding="utf-8")
    tok = compiler.get_tokenizer({"tokenizer": "offline-estimator-v2"})
    assert tok.identity == "offline-estimator-v2"
    assert tok.count(text) <= 1200, tok.count(text)
