"""server 核心函数单测:注入假 kimi client + 独立绑定表 + 假会话文件目录,不真调 kimi。"""
import itertools
import json
import os
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

from advisor_mcp.kimi_client import KimiError, SessionLostError
from advisor_mcp.server import (
    _close_impl,
    _consult_impl,
    _create_task_impl,
    _current_cc_session,
    _list_impl,
    _poll_impl,
    _resolve_entry,
    _session_file_for,
    _session_key,
)


def _finish_task(ctx, tid, timeout: float = 5.0):
    """等待后台咨询线程完成(轮询任务状态);超时抛 AssertionError。"""
    end = time.time() + timeout
    while time.time() < end:
        if ctx["tasks"][tid].status != "running":
            return ctx["tasks"][tid]
        time.sleep(0.01)
    raise AssertionError(f"任务 {tid} 未在 {timeout}s 内完成")


def _write_session(session_dir: Path, cwd: Path, cc_sid: str,
                   ts: float | None = None, mtime: float | None = None,
                   legacy: bool = False) -> Path:
    """按 server/hook 同算法命名写入会话标识文件(可选显式 ts/mtime 控制 TTL 与排序)。"""
    name = f"advisor-current-session-{_session_key(cwd)}"
    if not legacy:
        name += f"-{cc_sid[:8]}"
    path = session_dir / f"{name}.json"
    path.write_text(
        json.dumps({"session_id": cc_sid, "cwd": str(cwd), "ts": ts if ts is not None else time.time()}),
        encoding="utf-8",
    )
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


@pytest.fixture
def ctx(tmp_path):
    """注入假 kimi client + 独立绑定表 + 会话标识目录的上下文。"""
    fake = mock.Mock()
    fake.start_session.return_value = {
        "session_id": "session_fake", "text": "首答文本", "actions": [],
    }
    fake.consult.return_value = {"text": "方案文本", "actions": [{"name": "Glob", "ok": True, "result": "x"}]}
    from advisor_mcp.task_registry import TaskRegistry
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    _write_session(session_dir, tmp_path, "cc_dialog_1")
    return {
        "kimi": fake,
        "registry": TaskRegistry(tmp_path / ".advisor-tasks.json"),
        "cwd": tmp_path,
        "session_dir": session_dir,
        "tasks": {},
        "task_counter": itertools.count(1),
    }


def test_current_session_reads_latest_window(ctx):
    assert _current_cc_session(ctx) == "cc_dialog_1"


def test_current_session_prefers_newest_window(ctx):
    """同工程双窗口各写各的文件:取 mtime 最新者(后提交的窗口胜)。"""
    base = time.time()
    _write_session(ctx["session_dir"], ctx["cwd"], "cc_window_a", mtime=base - 100)
    _write_session(ctx["session_dir"], ctx["cwd"], "cc_window_b", mtime=base)
    assert _current_cc_session(ctx) == "cc_window_b"


def test_current_session_ignores_age(ctx):
    """无超时机制:只要同工程就认领,文件新旧不影响当选(崩溃残留靠 mtime 排序兜底)。"""
    # 清掉夹具默认文件,避免它(最新 mtime)抢占候选
    for p in ctx["session_dir"].glob("*.json"):
        p.unlink()
    old = time.time() - 25 * 3600  # 25 小时前的文件:依然可认领
    _write_session(ctx["session_dir"], ctx["cwd"], "cc_stale", ts=old, mtime=old)
    _write_session(ctx["session_dir"], ctx["cwd"], "cc_fresh", ts=time.time(), mtime=old + 10)
    assert _current_cc_session(ctx) == "cc_fresh"


def test_current_session_accepts_subdir_window(ctx):
    """hook 事件 cwd 为工程子目录(build/Desktop_Qt_... 等)时,工程根 server 也能认领。"""
    for p in ctx["session_dir"].glob("*.json"):
        p.unlink()
    sub = ctx["cwd"] / "build" / "Desktop_Qt_6_8_3_MinGW_64_bit-Release"
    _write_session(ctx["session_dir"], sub, "cc_build_window")
    assert _current_cc_session(ctx) == "cc_build_window"


def test_current_session_rejects_other_project(ctx):
    """其他工程的窗口文件(无祖先关系)不认,不会跨工程误绑。"""
    for p in ctx["session_dir"].glob("*.json"):
        p.unlink()
    _write_session(ctx["session_dir"], Path("C:/Other/Project"), "cc_other")
    assert _current_cc_session(ctx) is None


def test_current_session_legacy_file_still_read(ctx):
    """legacy 命名(无 sid 后缀)兼容:旧 hook 留下的文件仍可读。"""
    ctx["session_dir"] = ctx["session_dir"] / "legacy"
    ctx["session_dir"].mkdir()
    _write_session(ctx["session_dir"], ctx["cwd"], "cc_legacy", legacy=True)
    assert _current_cc_session(ctx) == "cc_legacy"


def test_current_session_missing_file(ctx):
    ctx["session_dir"] = ctx["session_dir"] / "empty"
    ctx["session_dir"].mkdir()
    assert _current_cc_session(ctx) is None


def test_session_file_isolated_by_cwd(monkeypatch):
    """不同工作目录定位不同会话文件(hook 与 server 算法一致,多窗口不互覆)。"""
    monkeypatch.setattr("pathlib.Path.home", staticmethod(lambda: Path("C:/fakehome")))
    f1 = _session_file_for(Path("C:/WorkSpace/AI_TOOL/daemonkey-agent"))
    f2 = _session_file_for(Path("C:/A_KGDZ_SVN/APP/BMUTesterProject"))
    assert f1 != f2
    # 同一 cwd(含大小写/尾分隔符差异)定位同一文件
    f3 = _session_file_for(Path("c:/workspace/ai_tool/daemonkey-agent/"))
    assert f1 == f3
    # 不同窗口(会话不同)定位不同文件
    assert _session_file_for(Path("C:/A/Proj"), "cc_aaa") != _session_file_for(Path("C:/A/Proj"), "cc_bbb")


def test_create_task_starts_kimi_and_binds(ctx):
    out = _create_task_impl(ctx, "修复解析器", "让解析器不卡死")
    assert "修复解析器" in out
    assert "顾问" in out
    ctx["kimi"].start_session.assert_called_once()
    assert ctx["registry"].get("cc_dialog_1").session_id == "session_fake"


def test_create_task_passes_goal_to_session(ctx):
    _create_task_impl(ctx, "任务A", "目标内容", context="背景内容")
    args, kwargs = ctx["kimi"].start_session.call_args
    assert kwargs["agent"] == "advisor-mcp"
    assert "目标内容" in kwargs["goal"]
    assert "背景内容" in kwargs["goal"]


def test_create_task_stores_goal_for_rebuild(ctx):
    """goal 持久化到绑定表:会话失效重建时回喂背景(自愈的前置)。"""
    _create_task_impl(ctx, "任务A", "目标内容")
    assert ctx["registry"].get("cc_dialog_1").goal == "目标内容"


def test_create_task_reuses_same_dialog(ctx):
    """对话级复用:同对话二次 create 不新建 kimi 会话,只改名。"""
    _create_task_impl(ctx, "任务A", "g")
    out = _create_task_impl(ctx, "任务B", "g2")
    assert "复用" in out
    assert ctx["kimi"].start_session.call_count == 1  # 只建过一次
    assert ctx["registry"].get("cc_dialog_1").task_name == "任务B"


def test_create_task_force_new_starts_second_session(ctx):
    _create_task_impl(ctx, "任务A", "g")
    _create_task_impl(ctx, "任务B", "g2", force_new=True)
    assert ctx["kimi"].start_session.call_count == 2


def test_create_task_without_current_session_rejected(ctx):
    empty = ctx["session_dir"] / "empty"
    empty.mkdir()
    ctx["session_dir"] = empty
    with pytest.raises(ValueError, match="对话标识"):
        _create_task_impl(ctx, "任务A", "g")


def test_create_task_error_mentions_session_file_name(ctx):
    """报错指向实际的会话标识文件名(不再写死旧单文件路径)。"""
    empty = ctx["session_dir"] / "empty"
    empty.mkdir()
    ctx["session_dir"] = empty
    with pytest.raises(ValueError, match="advisor-current-session"):
        _create_task_impl(ctx, "任务A", "g")


def test_consult_returns_task_id_async(ctx):
    """consult 立即返回任务号,结果经 poll 取回(异步化)。"""
    _create_task_impl(ctx, "任务A", "g")
    ctx["kimi"].consult.reset_mock()
    ctx["kimi"].consult.return_value = {"text": "破局方案", "actions": []}
    out = _consult_impl(ctx, "卡住了", mode="unstick")
    assert "已发起" in out and "t1" in out
    # 异步线程参数:绑定会话 + unstick 前缀已注入
    assert ctx["kimi"].consult.call_args.args[0] == "session_fake"
    assert "根因" in ctx["kimi"].consult.call_args.args[1]
    # poll 取回结果
    _finish_task(ctx, "t1")
    assert "破局方案" in _poll_impl(ctx, "t1")


def test_consult_with_explicit_task_id(ctx):
    """显式 task_id 走 find_by_name,可咨询其他对话的会话。"""
    _create_task_impl(ctx, "任务A", "g")
    other = ctx["registry"]
    other.create("cc_dialog_2", "其他会话", kimi_session_id="session_other")
    ctx["kimi"].consult.return_value = {"text": "他山方案", "actions": []}
    out = _consult_impl(ctx, "x", task_id="其他会话")
    assert "已发起" in out
    _finish_task(ctx, "t1")
    assert "他山方案" in _poll_impl(ctx, "t1")
    assert ctx["kimi"].consult.call_args.args[0] == "session_other"


def test_poll_running_then_done(ctx):
    """poll 先报运行中(顾问未返回),完成后返回结果。"""
    _create_task_impl(ctx, "任务A", "g")
    gate = threading.Event()  # 控制咨询线程何时完成

    def slow_consult(*args, **kwargs):
        gate.wait(timeout=5)
        return {"text": "慢答复", "actions": []}

    ctx["kimi"].consult.side_effect = slow_consult
    _consult_impl(ctx, "问题")
    while not ctx["kimi"].consult.called:
        time.sleep(0.01)
    assert "仍在思考" in _poll_impl(ctx, "t1")
    gate.set()
    _finish_task(ctx, "t1")
    assert "慢答复" in _poll_impl(ctx, "t1")


def test_poll_failed_reports_error(ctx):
    """kimi 失败 → poll 报失败原因(不抛,不吞)。"""
    _create_task_impl(ctx, "任务A", "g")
    ctx["kimi"].consult.side_effect = KimiError("kimi 超时(600s)")
    _consult_impl(ctx, "x")
    _finish_task(ctx, "t1")
    out = _poll_impl(ctx, "t1")
    assert "咨询失败" in out and "超时" in out


def test_poll_unknown_task(ctx):
    with pytest.raises(ValueError, match="任务不存在"):
        _poll_impl(ctx, "t99")


def test_consult_auto_creates_binding(ctx):
    """无绑定时 consult 自动建 kimi 会话并记录绑定,首答即咨询结果(不需先 create)。"""
    out = _consult_impl(ctx, "帮我看看这个报错")
    assert "自动建会话" in out
    _finish_task(ctx, "t1")  # 等后台线程完成(含建会话与记录绑定)
    # 自动建:start_session 被调,goal 就是消息本身(mode 前缀已注入)
    assert ctx["kimi"].start_session.call_count == 1
    assert "帮我看看" in ctx["kimi"].start_session.call_args.kwargs["goal"]
    # 绑定已记录(当前对话 → 新 kimi 会话)
    entry = ctx["registry"].get("cc_dialog_1")
    assert entry is not None and entry.session_id == "session_fake"
    # poll 取回首答
    out = _poll_impl(ctx, "t1")
    assert "首答文本" in out and "已自动新建" in out


def test_consult_after_close_auto_reopens(ctx):
    """closed 绑定不再复用:consult 自动开新会话(旧记录归档,新 kimi 会话绑定)。"""
    _create_task_impl(ctx, "任务A", "g")
    _close_impl(ctx)
    ctx["kimi"].start_session.return_value = {
        "session_id": "session_new", "text": "新会话首答", "actions": [],
    }
    _consult_impl(ctx, "x")
    _finish_task(ctx, "t1")
    assert "新会话首答" in _poll_impl(ctx, "t1")
    entry = ctx["registry"].get("cc_dialog_1")
    assert entry.status == "active" and entry.session_id == "session_new"


def test_consult_no_session_id_rejected(ctx):
    """读不到 CC 对话标识(无 hook 文件)时仍明确报错,不静默。"""
    empty = ctx["session_dir"] / "empty"
    empty.mkdir()
    ctx["session_dir"] = empty
    with pytest.raises(ValueError, match="读不到当前 CC 对话标识"):
        _consult_impl(ctx, "x")


def test_consult_invalid_mode(ctx):
    _create_task_impl(ctx, "任务A", "g")
    with pytest.raises(ValueError, match="mode 非法"):
        _consult_impl(ctx, "x", mode="chat")


def test_consult_rebuilds_lost_session(ctx):
    """会话失效自愈:consult 遇 SessionLostError → 用持久化 goal 重建并重试一次。"""
    # side_effect 必须先于 create 设置:create 消耗第 1 项,重建消耗第 2 项
    ctx["kimi"].start_session.side_effect = [
        {"session_id": "session_fake", "text": "首答", "actions": []},
        {"session_id": "session_rebuilt", "text": "重建首答", "actions": []},
    ]
    _create_task_impl(ctx, "任务A", "目标内容")
    # 第一次 consult 报会话失效,第二次成功
    ctx["kimi"].consult.side_effect = [
        SessionLostError("顾问会话已失效:session_fake · 需要重建"),
        {"text": "重建后的答复", "actions": []},
    ]
    _consult_impl(ctx, "继续")
    _finish_task(ctx, "t1")
    out = _poll_impl(ctx, "t1")
    assert "重建后的答复" in out
    assert "已自动重建" in out
    assert ctx["kimi"].start_session.call_count == 2
    assert ctx["registry"].get("cc_dialog_1").session_id == "session_rebuilt"
    # 重建 goal 里回喂了原任务目标
    assert "目标内容" in ctx["kimi"].start_session.call_args.kwargs["goal"]


def test_consult_rebuild_failure_reported_in_poll(ctx):
    """重建后重试仍失败 → 错误落到 poll(不抛,不吞)。"""
    ctx["kimi"].start_session.side_effect = [
        {"session_id": "session_fake", "text": "首答", "actions": []},
        {"session_id": "session_rebuilt", "text": "重建首答", "actions": []},
    ]
    _create_task_impl(ctx, "任务A", "g")
    ctx["kimi"].consult.side_effect = [
        SessionLostError("会话失效"),
        SessionLostError("会话又失效"),
    ]
    _consult_impl(ctx, "x")
    _finish_task(ctx, "t1")
    out = _poll_impl(ctx, "t1")
    assert "咨询失败" in out and "会话又失效" in out


def test_list_shows_binding(ctx):
    _create_task_impl(ctx, "任务A", "g")
    out = _list_impl(ctx)
    assert "任务A" in out
    assert "active" in out


def test_list_empty(ctx):
    assert "(还没有绑定" in _list_impl(ctx)


def test_close_defaults_to_current_dialog(ctx):
    _create_task_impl(ctx, "任务A", "g")
    assert "已关闭" in _close_impl(ctx)
    assert ctx["registry"].get("cc_dialog_1").status == "closed"


def test_close_explicit_task_id(ctx):
    _create_task_impl(ctx, "任务A", "g")
    out = _close_impl(ctx, task_id="任务A")
    assert "任务A" in out
    assert ctx["registry"].get("cc_dialog_1").status == "closed"


def test_close_without_binding_rejected(ctx):
    with pytest.raises(ValueError, match="没有可关闭的绑定"):
        _close_impl(ctx)


def test_resolve_entry_prefers_task_id(ctx):
    _create_task_impl(ctx, "任务A", "g")
    other = ctx["registry"]
    other.create("cc_dialog_2", "其他会话", kimi_session_id="session_other")
    assert _resolve_entry(ctx, "其他会话").session_id == "session_other"
    assert _resolve_entry(ctx, "").session_id == "session_fake"
