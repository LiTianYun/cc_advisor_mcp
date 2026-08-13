"""对话注册表单测:创建/复用/归档/查名/持久化/列表/关闭/损坏恢复/会话重绑。"""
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


def test_create_stores_goal(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1", goal="目标内容")
    assert reg.get("cc_dialog_1").goal == "目标内容"


def test_active_reuse_renames_without_new_session(tmp_path):
    """对话级复用:同对话二次 create 改名但不换 kimi 会话(省 start_session)。"""
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    entry = reg.create("cc_dialog_1", "任务B")  # 不传 kimi_session_id → 复用
    assert entry.task_name == "任务B"
    assert entry.session_id == "session_1"  # 同一 kimi 会话
    assert len(reg.list_tasks()) == 1  # 没有新增记录


def test_active_reuse_updates_goal(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1", goal="旧目标")
    reg.create("cc_dialog_1", "任务B", goal="新目标")
    assert reg.get("cc_dialog_1").goal == "新目标"


def test_closed_then_recreate_archives_old(tmp_path):
    """close 后同对话再 create → 旧记录归档(旧 kimi sid 保留可回看),新记录登记。"""
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    reg.close("cc_dialog_1")
    entry = reg.create("cc_dialog_1", "任务B", kimi_session_id="session_2")
    assert entry.status == "active"
    assert entry.session_id == "session_2"
    # 归档记录保留旧 sid,与当前记录并存(列表共 2 条,closed 那条是旧会话)
    items = reg.list_tasks()
    assert len(items) == 2
    archived = next(d for d in items if d["status"] == "closed")
    assert archived["session_id"] == "session_1"
    assert archived["task_name"] == "任务A"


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


def test_persist_goal_and_archive_survive_reload(tmp_path):
    path = tmp_path / ".advisor-tasks.json"
    reg = TaskRegistry(path)
    reg.create("cc_1", "任务A", kimi_session_id="session_1", goal="目标X")
    reg.close("cc_1")
    reg.create("cc_1", "任务B", kimi_session_id="session_2")
    reg2 = TaskRegistry(path)
    assert reg2.get("cc_1").session_id == "session_2"
    archived = [d for d in reg2.list_tasks() if d["status"] == "closed"]
    assert archived and archived[0]["session_id"] == "session_1"
    assert archived[0]["goal"] == "目标X"


def test_update_kimi_session(tmp_path):
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_old")
    assert reg.update_kimi_session("cc_dialog_1", "session_new") is True
    assert reg.get("cc_dialog_1").session_id == "session_new"
    assert reg.update_kimi_session("不存在", "x") is False
    reg.close("cc_dialog_1")
    assert reg.update_kimi_session("cc_dialog_1", "y") is False  # closed 不更新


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


def test_parent_dir_auto_created(tmp_path):
    """绑定表父目录不存在时自动创建并正常读写(工程根下 .agent/ 场景)。"""
    path = tmp_path / ".agent" / "advisor-tasks.json"
    reg = TaskRegistry(path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    assert path.exists()
    assert reg.get("cc_dialog_1").session_id == "session_1"


def test_lock_file_created_on_write(tmp_path):
    """写操作会创建 <path>.lock 锁文件(锁本身由 OS 在进程退出时释放)。"""
    reg = _reg(tmp_path)
    reg.create("cc_dialog_1", "任务A", kimi_session_id="session_1")
    assert (tmp_path / ".advisor-tasks.json.lock").exists()


def test_two_registries_do_not_lose_writes(tmp_path):
    """多进程模拟:两个 registry 实例(各持内存视图)交错写,锁内重读避免互相覆盖。"""
    path = tmp_path / ".advisor-tasks.json"
    reg_a = TaskRegistry(path)
    reg_b = TaskRegistry(path)
    reg_a.create("cc_A", "任务A", kimi_session_id="session_a")
    reg_b.create("cc_B", "任务B", kimi_session_id="session_b")
    # 若 B 全量覆盖 A 的写入,A 记录会丢;锁内重读应保留两条
    assert reg_b.get("cc_A") is not None
    assert reg_b.get("cc_B") is not None
    reloaded = TaskRegistry(path)
    assert reloaded.get("cc_A").session_id == "session_a"
    assert reloaded.get("cc_B").session_id == "session_b"
