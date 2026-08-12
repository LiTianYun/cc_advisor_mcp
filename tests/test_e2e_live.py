"""端到端验证(真实 kimi 链路):对话级绑定 —— 同一 CC 对话 create 两次复用同一会话。

需要真实 kimi CLI + 登录态,默认跳过;手动运行:`pytest -m e2e`。
验证点:
  1. 第一次 create:真实建 kimi 会话(start_session 计数 = 1)
  2. 第二次 create(同对话、改任务名):走复用分支,不再调 kimi(计数仍 = 1)
  3. 绑定表落盘 1 条记录,任务名已更新,kimi session_id 不变
  4. consult 追问暗号:顾问记得第一轮上下文(证明复用的是同一会话)
"""
import itertools
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from advisor_mcp.kimi_client import KimiClient
from advisor_mcp.server import _consult_impl, _create_task_impl, _poll_impl, _session_key
from advisor_mcp.task_registry import TaskRegistry

pytestmark = pytest.mark.e2e

CODEWORD = "BLUE-4217"


def _write_session_file(session_dir: Path, cwd: Path, cc_sid: str) -> Path:
    """模拟 hook:按 cwd hash + 会话前缀写会话标识文件(与 hook/server 同算法)。"""
    name = f"advisor-current-session-{_session_key(cwd)}-{cc_sid[:8]}"
    path = session_dir / f"{name}.json"
    path.write_text(
        json.dumps({"session_id": cc_sid, "cwd": str(cwd), "ts": time.time()}),
        encoding="utf-8",
    )
    return path


@pytest.mark.skipif(shutil.which("kimi") is None, reason="需要 kimi CLI(含登录态)")
def test_dialog_reuse_and_memory(tmp_path):
    fake_cc_sid = f"e2e-conv-{int(time.time())}"
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    _write_session_file(session_dir, tmp_path, fake_cc_sid)

    # 构造与 build_server 相同的 ctx,但包一层 start_session 计数
    kimi = KimiClient(cwd=tmp_path)
    real_start = kimi.start_session
    calls = {"n": 0, "sids": []}

    def counting_start(*a, **kw):
        calls["n"] += 1
        res = real_start(*a, **kw)
        calls["sids"].append(res["session_id"])
        return res

    kimi.start_session = counting_start
    ctx = {
        "kimi": kimi,
        "registry": TaskRegistry(tmp_path / ".advisor-tasks.json"),
        "cwd": tmp_path,
        "session_dir": session_dir,
        "tasks": {},
        "task_counter": itertools.count(1),
    }

    # 1) 第一次 create(真实建 kimi 会话,目标里埋暗号)
    out1 = _create_task_impl(
        ctx, "绑定修复验证", goal=f"记住暗号 {CODEWORD},之后我问你要能复述。只回复:已记住。",
    )
    sid1 = ctx["registry"].get(fake_cc_sid).session_id

    # 2) 第二次 create(同一对话,换个任务名 —— 应复用,不再建 kimi 会话)
    out2 = _create_task_impl(ctx, "改名后的任务", goal="不应被发送的新目标")
    sid2 = ctx["registry"].get(fake_cc_sid).session_id

    # 3) consult 追问暗号(异步发起 → poll 取回,验证复用的会话确实记得上下文)
    out3 = _consult_impl(ctx, "刚才让你记住的暗号是什么?只回答暗号本身。")
    tid = re.search(r"#(t\d+)", out3).group(1)
    end = time.time() + 700
    while ctx["tasks"][tid].status == "running" and time.time() < end:
        time.sleep(5)
    ans = _poll_impl(ctx, tid)

    # ---- 断言 ----
    assert calls["n"] == 1, f"start_session 被调了 {calls['n']} 次(应为 1 次)"
    assert sid1 == sid2, f"两次 create 的 kimi 会话不同: {sid1} vs {sid2}"
    assert "已复用" in out2, "第二次 create 输出未提示复用"
    disk = json.loads((tmp_path / ".advisor-tasks.json").read_text(encoding="utf-8"))
    assert len(disk) == 1, f"绑定表应有 1 条记录,实际 {len(disk)} 条"
    entry = disk.get(fake_cc_sid)
    assert entry and entry["task_name"] == "改名后的任务", f"任务名未更新: {entry}"
    assert CODEWORD in ans, f"consult 未复述出暗号 {CODEWORD}(会话记忆存疑): {ans[:200]}"
