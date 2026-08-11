"""kimi_client 单测:命令构造 / stream-json 解析 / 错误传播(mock subprocess,不真调 kimi)。"""
import json
from pathlib import Path
from unittest import mock

import pytest

from advisor_mcp.kimi_client import KimiClient, KimiError

RESUME_HINT_SAMPLE = (
    '{"role":"meta","type":"system.version","version":"0.34.0"}\n'
    '{"role":"assistant","content":"2"}\n'
    '{"role":"meta","type":"session.resume_hint",'
    '"session_id":"session_123","command":"kimi -r session_123"}\n'
)


def _fake_run(stdout: str = "", stderr: str = "", rc: int = 0) -> mock.Mock:
    p = mock.Mock()
    p.stdout = stdout
    p.stderr = stderr
    p.returncode = rc
    return p


def _client(tmp_path: Path) -> KimiClient:
    # 显式指定 kimi_bin · 测试关注命令构造,不依赖机器上 which 解析
    return KimiClient(kimi_bin="kimi", cwd=tmp_path)


def test_start_session_extracts_session_id(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.run", return_value=_fake_run(RESUME_HINT_SAMPLE)):
        sid = c.start_session(agent="advisor-mcp", goal="目标")
    assert sid == "session_123"


def test_start_session_command_shape(tmp_path):
    c = _client(tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return _fake_run(RESUME_HINT_SAMPLE)

    with mock.patch("subprocess.run", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="目标")
    assert calls["args"][0] == "kimi"
    assert "--agent" in calls["args"] and "advisor-mcp" in calls["args"]
    assert "-p" in calls["args"] and "目标" in calls["args"]
    assert "--output-format" in calls["args"] and "stream-json" in calls["args"]


def test_start_session_no_hint_raises(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.run",
                    return_value=_fake_run('{"role":"assistant","content":"2"}\n')):
        with pytest.raises(KimiError, match="session_id"):
            c.start_session(agent="advisor-mcp", goal="目标")


def test_run_uses_utf8_encoding(tmp_path):
    """Windows 默认 cp936 解不了 kimi 的 UTF-8 JSON · 必须显式 UTF-8 解码(回归测试)。"""
    c = _client(tmp_path)
    kwargs = {}

    def spy(args, **kw):
        kwargs.update(kw)
        return _fake_run(RESUME_HINT_SAMPLE)

    with mock.patch("subprocess.run", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="目标")
    assert kwargs.get("encoding") == "utf-8"


def test_default_bin_uses_which(tmp_path, monkeypatch):
    # Windows 上 kimi 是 .cmd/.EXE shim · 默认 bin 走 shutil.which 解析完整路径
    monkeypatch.setattr("shutil.which", lambda name: "C:\\fake\\kimi.EXE")
    c = KimiClient(cwd=tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return _fake_run(RESUME_HINT_SAMPLE)

    with mock.patch("subprocess.run", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="g")
    assert calls["args"][0] == "C:\\fake\\kimi.EXE"


def test_consult_command_uses_session(tmp_path):
    c = _client(tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return _fake_run('{"role":"assistant","content":"方案"}\n')

    with mock.patch("subprocess.run", side_effect=spy):
        c.consult("session_123", "请出施工单")
    assert "-S" in calls["args"] and "session_123" in calls["args"]
    assert "请出施工单" in calls["args"]


def test_consult_collects_text_and_actions(tmp_path):
    c = _client(tmp_path)
    out = (
        '{"role":"assistant","tool_calls":[{"id":"t1","function":'
        '{"name":"Glob","arguments":"{\\"pattern\\":\\"*.py\\"}"}}]}\n'
        '{"role":"tool","tool_call_id":"t1","content":"文件列表"}\n'
        '{"role":"assistant","content":"统计完成"}\n'
    )
    with mock.patch("subprocess.run", return_value=_fake_run(out)):
        res = c.consult("session_123", "数文件")
    assert res["text"] == "统计完成"
    assert len(res["actions"]) == 1
    assert res["actions"][0]["name"] == "Glob"
    assert res["actions"][0]["ok"] is True


def test_consult_marks_error_tool(tmp_path):
    c = _client(tmp_path)
    out = (
        '{"role":"assistant","tool_calls":[{"id":"t1","function":{"name":"Bash"}}]}\n'
        '{"role":"tool","tool_call_id":"t1","content":"Error: boom"}\n'
        '{"role":"assistant","content":"失败"}\n'
    )
    with mock.patch("subprocess.run", return_value=_fake_run(out)):
        res = c.consult("session_123", "x")
    assert res["actions"][0]["ok"] is False


def test_nonzero_exit_raises(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.run", return_value=_fake_run("", stderr="boom", rc=1)):
        with pytest.raises(KimiError, match="boom"):
            c.consult("session_123", "x")


def test_missing_bin_raises(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(KimiError, match="找不到 kimi"):
            c.consult("session_123", "x")


def test_timeout_raises(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.run",
                    side_effect=__import__("subprocess").TimeoutExpired("kimi", 1)):
        with pytest.raises(KimiError, match="超时"):
            c.consult("session_123", "x")
