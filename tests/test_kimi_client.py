"""kimi_client 单测:命令构造 / stream-json 解析 / 错误传播 / 双超时(mock Popen,不真调 kimi)。"""
import json
from pathlib import Path
from unittest import mock

import pytest

from advisor_mcp.kimi_client import KimiClient, KimiError, SessionLostError

RESUME_HINT_SAMPLE = (
    '{"role":"meta","type":"system.version","version":"0.34.0"}\n'
    '{"role":"assistant","content":"2"}\n'
    '{"role":"meta","type":"session.resume_hint",'
    '"session_id":"session_123","command":"kimi -r session_123"}\n'
)


class FakeProc:
    """模拟 Popen:stdout/stderr 为行迭代器,wait/kill 可追踪,可注入超时异常。"""

    def __init__(self, out_lines=(), err_lines=(), rc=0, wait_exc=None):
        self.stdout = iter(out_lines)
        self.stderr = iter(err_lines)
        self.returncode = rc
        self.killed = False
        self._wait_exc = wait_exc

    def wait(self, timeout=None):
        if self._wait_exc is not None:
            raise self._wait_exc
        return self.returncode

    def kill(self):
        self.killed = True


def _client(tmp_path: Path, first_byte_sec: float = 30) -> KimiClient:
    # 显式指定 kimi_bin · 测试关注命令构造,不依赖机器上 which 解析
    return KimiClient(kimi_bin="kimi", cwd=tmp_path, first_byte_sec=first_byte_sec)


def _popen(proc: FakeProc) -> mock.patch:
    return mock.patch("subprocess.Popen", return_value=proc)


def test_start_session_extracts_session_id(tmp_path):
    c = _client(tmp_path)
    with _popen(FakeProc(out_lines=RESUME_HINT_SAMPLE.splitlines())):
        res = c.start_session(agent="advisor-mcp", goal="目标")
    assert res["session_id"] == "session_123"


def test_start_session_returns_first_answer(tmp_path):
    """建会话与首答一次完成:返回的 text 是创建时顾问的回答(自动绑定的数据源)。"""
    c = _client(tmp_path)
    out = [
        '{"role":"meta","type":"session.resume_hint","session_id":"session_abc"}',
        '{"role":"assistant","content":"方案已出"}',
    ]
    with _popen(FakeProc(out_lines=out)):
        res = c.start_session(agent="advisor-mcp", goal="出方案")
    assert res["session_id"] == "session_abc"
    assert res["text"] == "方案已出"


def test_start_session_command_shape(tmp_path):
    c = _client(tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return FakeProc(out_lines=RESUME_HINT_SAMPLE.splitlines())

    with mock.patch("subprocess.Popen", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="目标")
    assert calls["args"][0] == "kimi"
    assert "--agent" in calls["args"] and "advisor-mcp" in calls["args"]
    assert "-p" in calls["args"] and "目标" in calls["args"]
    assert "--output-format" in calls["args"] and "stream-json" in calls["args"]


def test_start_session_no_hint_raises(tmp_path):
    c = _client(tmp_path)
    with _popen(FakeProc(out_lines=['{"role":"assistant","content":"2"}'])):
        with pytest.raises(KimiError, match="session_id"):
            c.start_session(agent="advisor-mcp", goal="目标")


def test_popen_uses_utf8_encoding(tmp_path):
    """Windows 默认 cp936 解不了 kimi 的 UTF-8 JSON · 必须显式 UTF-8 解码(回归测试)。"""
    c = _client(tmp_path)
    kwargs = {}

    def spy(args, **kw):
        kwargs.update(kw)
        return FakeProc(out_lines=RESUME_HINT_SAMPLE.splitlines())

    with mock.patch("subprocess.Popen", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="目标")
    assert kwargs.get("encoding") == "utf-8"


def test_default_bin_uses_which(tmp_path, monkeypatch):
    # Windows 上 kimi 是 .cmd/.EXE shim · 默认 bin 走 shutil.which 解析完整路径
    monkeypatch.setattr("shutil.which", lambda name: "C:\\fake\\kimi.EXE")
    c = KimiClient(cwd=tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return FakeProc(out_lines=RESUME_HINT_SAMPLE.splitlines())

    with mock.patch("subprocess.Popen", side_effect=spy):
        c.start_session(agent="advisor-mcp", goal="g")
    assert calls["args"][0] == "C:\\fake\\kimi.EXE"


def test_consult_command_uses_session(tmp_path):
    c = _client(tmp_path)
    calls = {}

    def spy(args, **kw):
        calls["args"] = args
        return FakeProc(out_lines=['{"role":"assistant","content":"方案"}'])

    with mock.patch("subprocess.Popen", side_effect=spy):
        c.consult("session_123", "请出施工单")
    assert "-S" in calls["args"] and "session_123" in calls["args"]
    assert "请出施工单" in calls["args"]


def test_consult_collects_text_and_actions(tmp_path):
    c = _client(tmp_path)
    out = [
        '{"role":"assistant","tool_calls":[{"id":"t1","function":'
        '{"name":"Glob","arguments":"{\\"pattern\\":\\"*.py\\"}"}}]}',
        '{"role":"tool","tool_call_id":"t1","content":"文件列表"}',
        '{"role":"assistant","content":"统计完成"}',
    ]
    with _popen(FakeProc(out_lines=out)):
        res = c.consult("session_123", "数文件")
    assert res["text"] == "统计完成"
    assert len(res["actions"]) == 1
    assert res["actions"][0]["name"] == "Glob"
    assert res["actions"][0]["ok"] is True


def test_consult_marks_error_tool_by_prefix(tmp_path):
    c = _client(tmp_path)
    out = [
        '{"role":"assistant","tool_calls":[{"id":"t1","function":{"name":"Bash"}}]}',
        '{"role":"tool","tool_call_id":"t1","content":"Error: boom"}',
        '{"role":"assistant","content":"失败"}',
    ]
    with _popen(FakeProc(out_lines=out)):
        res = c.consult("session_123", "x")
    assert res["actions"][0]["ok"] is False


def test_consult_marks_error_tool_by_is_error_field(tmp_path):
    """结构化 is_error 字段优先:内容正常但 is_error=true 也算失败。"""
    c = _client(tmp_path)
    out = [
        '{"role":"assistant","tool_calls":[{"id":"t1","function":{"name":"Read"}}]}',
        '{"role":"tool","tool_call_id":"t1","content":"结果文本","is_error":true}',
        '{"role":"assistant","content":"失败"}',
    ]
    with _popen(FakeProc(out_lines=out)):
        res = c.consult("session_123", "x")
    assert res["actions"][0]["ok"] is False


def test_consult_session_lost_raises(tmp_path):
    """实测形态:会话失效时退出码 0,stdout 含 Session "..." not found → SessionLostError。"""
    c = _client(tmp_path)
    out = [
        '{"role":"meta","type":"system.version","version":"0.34.0"}',
        'error: failed to run prompt: Session "session_dead" not found.',
    ]
    with _popen(FakeProc(out_lines=out)):
        with pytest.raises(SessionLostError, match="session_dead"):
            c.consult("session_dead", "x")


def test_nonzero_exit_raises(tmp_path):
    c = _client(tmp_path)
    with _popen(FakeProc(out_lines=[], err_lines=["boom"], rc=1)):
        with pytest.raises(KimiError, match="boom"):
            c.consult("session_123", "x")


def test_missing_bin_raises(tmp_path):
    c = _client(tmp_path)
    with mock.patch("subprocess.Popen", side_effect=FileNotFoundError):
        with pytest.raises(KimiError, match="找不到 kimi"):
            c.consult("session_123", "x")


def test_total_timeout_raises(tmp_path):
    c = _client(tmp_path)
    import subprocess as _sp
    proc = FakeProc(out_lines=['{"role":"assistant","content":"1"}'],
                    wait_exc=_sp.TimeoutExpired("kimi", 1))
    with _popen(proc):
        with pytest.raises(KimiError, match="超时"):
            c.consult("session_123", "x")
    assert proc.killed  # 超时后必须杀掉子进程


def test_default_no_total_timeout(tmp_path):
    """默认不设总时长上限:深咨询可跑任意久(wait 不带 timeout,等 kimi 自然结束)。"""
    c = _client(tmp_path)
    assert c._timeout is None
    with _popen(FakeProc(out_lines=['{"role":"assistant","content":"深咨询答毕"}'])):
        res = c.consult("session_123", "x")
    assert res["text"] == "深咨询答毕"  # 不抛超时,正常取回结果


def test_first_byte_timeout_raises(tmp_path):
    """kimi 无任何输出(首字节 30s 不出现)→ 快速失败并杀进程。"""
    c = _client(tmp_path, first_byte_sec=0.1)
    proc = FakeProc(out_lines=[], err_lines=[])  # 永不产出首行
    with _popen(proc):
        with pytest.raises(KimiError, match="首字节超时"):
            c.consult("session_123", "x")
    assert proc.killed
