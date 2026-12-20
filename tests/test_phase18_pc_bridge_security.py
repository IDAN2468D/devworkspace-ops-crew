"""Offline Zero-Trust security tests for Phase 18 Track 1 (services/local_pc_bridge)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.main import (
    HMAC_SIGNATURE_HEADER,
    HMAC_TIMESTAMP_HEADER,
    create_app,
)
from services.local_pc_bridge.security_guard import (
    KillSwitchState,
    compute_bridge_hmac,
    validate_path_in_allowlist,
    validate_powershell_alias,
)

TEST_SECRET = "test-pc-bridge-secret-phase18"


def _signed_headers(body: bytes, *, ts: float | None = None, secret: str = TEST_SECRET) -> dict[str, str]:
    stamp = str(int(time.time() if ts is None else ts))
    sig = compute_bridge_hmac(secret, stamp, body)
    return {
        "Content-Type": "application/json",
        HMAC_TIMESTAMP_HEADER: stamp,
        HMAC_SIGNATURE_HEADER: sig,
    }


def _make_client(tmp_path: Path) -> tuple[TestClient, KillSwitchState]:
    cfg = PCBridgeSettings(
        pc_bridge_host="127.0.0.1",
        pc_bridge_port=8787,
        pc_bridge_secret=TEST_SECRET,
        pc_allowed_roots=str(tmp_path),
    )
    ks = KillSwitchState()
    return TestClient(create_app(settings=cfg, kill_switch=ks)), ks


def test_bind_host_blocks_non_loopback() -> None:
    with pytest.raises(ValueError, match="127.0.0.1"):
        PCBridgeSettings(pc_bridge_host="0.0.0.0", pc_bridge_secret=TEST_SECRET)
    with pytest.raises(ValueError, match="127.0.0.1"):
        PCBridgeSettings(pc_bridge_host="192.168.1.10", pc_bridge_secret=TEST_SECRET)


def test_path_traversal_and_hard_deny_list(tmp_path: Path) -> None:
    ok_file = tmp_path / "notes.txt"
    ok_file.write_text("hello", encoding="utf-8")
    assert validate_path_in_allowlist(ok_file, [tmp_path]) == ok_file.resolve()

    with pytest.raises(PermissionError, match="traversal"):
        validate_path_in_allowlist(f"{tmp_path}/../outside.txt", [tmp_path])

    for forbidden in (
        tmp_path / ".env",
        tmp_path / ".env.local",
        tmp_path / ".ssh" / "id_rsa",
        tmp_path / "secrets" / "token.json",
        r"C:\Windows\System32\cmd.exe",
        r"C:\Users\dev\AppData\Local\Google\Chrome\User Data\Default\Cookies",
    ):
        with pytest.raises(PermissionError):
            validate_path_in_allowlist(forbidden, [tmp_path, r"C:\Windows", r"C:\Users\dev"])


def test_powershell_alias_blocks_raw_and_metachars() -> None:
    allowed = ("git_status", "docker_ps", "disk_usage")
    assert validate_powershell_alias("git_status", [], allowed) == "git_status"

    for bad_alias, bad_args in (
        ("Get-Process; Remove-Item C:\\", []),
        ("whoami", []),
        ("git_status", ["--help;whoami"]),
        ("git_status", ["| calc.exe"]),
        ("git_status", ["$(id)"]),
        ("git_status", ["-EncodedCommand AAA"]),
        ("git_status", ["iex http://evil"]),
        ("git_status", ["`whoami`"]),
        ("git_status", ["a > b"]),
        ("git_status", ["a & b"]),
    ):
        with pytest.raises(PermissionError):
            validate_powershell_alias(bad_alias, bad_args, allowed)


def test_hmac_verification_and_replay_guard(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    # /health is unauthenticated
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Missing HMAC headers -> 401
    assert client.get("/pc/stats").status_code == 401

    # Expired timestamp (anti-replay > 60s) -> 401
    stale_hdrs = _signed_headers(b"", ts=time.time() - 120)
    assert client.get("/pc/stats", headers=stale_hdrs).status_code == 401

    # Wrong signature -> 401
    bad_hdrs = _signed_headers(b"", secret="wrong-secret")
    assert client.get("/pc/stats", headers=bad_hdrs).status_code == 401

    # Valid HMAC -> 200
    good_hdrs = _signed_headers(b"")
    stats = client.get("/pc/stats", headers=good_hdrs)
    assert stats.status_code == 200
    assert stats.json()["disk_free_gb"] >= 0.0


def test_file_ops_app_launch_and_ps_alias_offline(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    sample = tmp_path / "sample.txt"
    sample.write_text("contact 050-1234567 token=sk-123456789012345678901234", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=nope", encoding="utf-8")

    list_body = json.dumps({"root_path": str(tmp_path), "pattern": "*"}).encode()
    resp_list = client.post("/pc/files/list", content=list_body, headers=_signed_headers(list_body))
    assert resp_list.status_code == 200
    listed = json.loads(resp_list.json()["stdout"])
    names = [item["name"] for item in listed["entries"]]
    assert "sample.txt" in names and ".env" not in names

    read_body = json.dumps({"file_path": str(sample)}).encode()
    resp_read = client.post("/pc/files/read", content=read_body, headers=_signed_headers(read_body))
    assert resp_read.status_code == 200
    assert "050-1234567" not in resp_read.json()["stdout"]
    assert "sk-1234567890" not in resp_read.json()["stdout"]

    dest = tmp_path / "sorted" / "sample.txt"
    dry_body = json.dumps({"source_path": str(sample), "dest_path": str(dest), "dry_run": True}).encode()
    resp_dry = client.post("/pc/files/move", content=dry_body, headers=_signed_headers(dry_body))
    assert resp_dry.status_code == 200 and resp_dry.json()["status"] == "dry_run"
    assert sample.exists() and not dest.exists()

    move_body = json.dumps({"source_path": str(sample), "dest_path": str(dest), "dry_run": False}).encode()
    resp_mv = client.post("/pc/files/move", content=move_body, headers=_signed_headers(move_body))
    assert resp_mv.status_code == 200 and resp_mv.json()["status"] == "ok"
    assert dest.exists() and not sample.exists()

    app_body = json.dumps({"app_name": "vscode", "dry_run": True}).encode()
    assert client.post("/pc/apps/launch", content=app_body, headers=_signed_headers(app_body)).json()["status"] == "dry_run"

    bad_app = json.dumps({"app_name": "cmd", "dry_run": True}).encode()
    assert client.post("/pc/apps/launch", content=bad_app, headers=_signed_headers(bad_app)).status_code == 403

    ps_body = json.dumps({"command_alias": "git_status", "dry_run": True}).encode()
    assert client.post("/pc/powershell/run", content=ps_body, headers=_signed_headers(ps_body)).json()["status"] == "dry_run"

    bad_ps = json.dumps({"command_alias": "rm -rf /", "dry_run": True}).encode()
    assert client.post("/pc/powershell/run", content=bad_ps, headers=_signed_headers(bad_ps)).status_code == 403


def test_kill_switch_locks_all_non_health_routes(tmp_path: Path) -> None:
    client, ks = _make_client(tmp_path)
    kill_body = json.dumps({"reason": "user stop", "triggered_by": "admin"}).encode()
    kill_resp = client.post("/pc/kill", content=kill_body, headers=_signed_headers(kill_body))
    assert kill_resp.status_code == 200 and kill_resp.json()["killed"] is True
    assert ks.killed is True

    # /health stays 200 with killed=True
    health = client.get("/health")
    assert health.status_code == 200 and health.json()["killed"] is True

    # Authenticated endpoints now return 503
    assert client.get("/pc/stats", headers=_signed_headers(b"")).status_code == 503
    list_body = json.dumps({"root_path": str(tmp_path)}).encode()
    assert client.post("/pc/files/list", content=list_body, headers=_signed_headers(list_body)).status_code == 503


def test_resolve_app_executable_falls_back_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from services.local_pc_bridge.config import resolve_app_executable

    fake_code = tmp_path / "Programs" / "Microsoft VS Code" / "Code.exe"
    fake_code.parent.mkdir(parents=True)
    fake_code.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: f"C:/bin/{name}.exe" if name == "custom" else None)
    assert resolve_app_executable("vscode", "code") == str(fake_code)
    assert resolve_app_executable("custom", "custom") == "C:/bin/custom.exe"
    assert resolve_app_executable("unknown", "missing_bin") == "missing_bin"
