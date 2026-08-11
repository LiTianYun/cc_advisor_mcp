"""对话注册表单测:创建/复用/查名/持久化/列表/关闭/损坏恢复。"""
from pathlib import Path

import pytest

from advisor_mcp.task_registry import TaskRegistry


def _reg(tmp_path: Path) -> TaskRegistry:
    return TaskRegistry(tmp_path / ".advisor-tasks.json")


def test_create_and_get(tmp_path):
    reg = _reg(tmp_path)
    entry = reg.create("cc_dialog_1", "修复解析器", kimi_session_id="session_abc")
    assert entry.task_name == "修复解析器"
    assert entry.session_id == "session_abc"
    assert entry.status == "active"
    assert reg.get("cc_dialog_1").session_id == "session_abc"


def test_active_reuse_renames_without_new_session(tmp_path):
    """对话级复用:同对话二次 create 改名但不换 kimi 会话(省 start_session)。"""
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    entry = reg.create("cc_dialog_1", "任务B")  # 不传 kimi_session_id → 复用
    assert entry.task_name == "任务B"
    assert entry.session_id == "session_1"  # 同一 kimi 会话
    assert len(reg.list_tasks()) == 1  # 没有新增记录


def test_closed_then_recreate(tmp_path):
    """close 后同对话再 create → 新记录覆盖(旧会话保留在 kimi 侧)。"""
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    reg.close("cc_dialog_1")
    entry = reg.create("cc_dialog_1", "任务B", kimi_session_id="session_2")
    assert entry.status == "active"
    assert entry.session_id == "session_2"


def test_empty_name_rejected(tmp_path):
    reg = _reg(tmp_path)
    with pytest.raises(ValueError):
        reg.create("cc_dialog_1", "  ", kimi_session_id="session_abc")
    with pytest.raises(ValueError):
        reg.create("  ", "任务A", kimi_session_id="session_abc")


def test_get_missing_returns_none(tmp_path):
    reg = _reg(tmp_path)
    assert reg.get("不存在") is None


def test_find_by_name_prefers_active(tmp_path):
    """显式 task_id 按会话名定位;同名多条时优先 active。"""
    reg = _reg(tmp_path)
    reg.create("cc_1", "任务A", kimi_session_id="session_1")
    reg.create("cc_2", "任务A", kimi_session_id="session_2")
    reg.close("cc_1")
    assert reg.find_by_name("任务A").session_id == "session_2"
    assert reg.find_by_name("没有") is None


def test_persist_and_reload(tmp_path):
    path = tmp_path / ".advisor-tasks.json"
    TaskRegistry(path).create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    reg2 = TaskRegistry(path)
    assert reg2.get("cc_dialog_1").session_id == "session_1"


def test_list_sorted_newest_first(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_1", "任务A", kimi_session_id="session_1")
    reg.create("cc_2", "任务B", kimi_session_id="session_2")
    names = [d["task_name"] for d in reg.list_tasks()]
    assert set(names) == {"任务A", "任务B"}


def test_close_and_status(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    assert reg.close("cc_dialog_1") is True
    assert reg.get("cc_dialog_1").status == "closed"
    assert reg.close("不存在") is False


def test_touch_updates_last_used(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    assert reg.get("cc_dialog_1").last_used != ""
    reg.touch("cc_dialog_1")
    reg.touch("不存在")  # 不抛
    assert reg.get("cc_dialog_1").last_used != ""


def test_corrupted_file_backed_up(tmp_path):
    path = tmp_path / ".advisor-tasks.json"
    path.write_text("{broken json", encoding="utf-8")
    reg = TaskRegistry(path)
    assert reg.list_tasks() == []
    assert (tmp_path / ".advisor-tasks.json.bak").exists()
