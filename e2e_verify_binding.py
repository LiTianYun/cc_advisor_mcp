# -*- coding: utf-8 -*-
"""端到端验证:对话级绑定修复 —— 同一 CC 对话 create 两次应复用同一 kimi 会话。

真实链路:hook 文件 → _current_cc_session → TaskRegistry(落盘)→ 真实 KimiClient(kimi CLI)。
验证点:
  1. 第一次 create:真实建 kimi 会话(start_session 计数 = 1)
  2. 第二次 create(同对话、改任务名):走复用分支,不再调 kimi(计数仍 = 1)
  3. 绑定表落盘仅 1 条记录,任务名已更新,kimi session_id 不变
  4. consult 追问暗号:顾问记得第一轮上下文(证明复用的是同一会话)
结束后恢复原 hook 文件、清理临时工程目录。
"""
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from advisor_mcp.kimi_client import KimiClient
from advisor_mcp.server import (
    CURRENT_SESSION_FILE,
    _consult_impl,
    _create_task_impl,
)
from advisor_mcp.task_registry import TaskRegistry

CODEWORD = "BLUE-4217"
fake_cc_sid = f"e2e-conv-{int(time.time())}"

orig_hook = CURRENT_SESSION_FILE.read_text(encoding="utf-8") if CURRENT_SESSION_FILE.exists() else None
tmp = Path(tempfile.mkdtemp(prefix="advisor-e2e-"))

failures = []

try:
    # 1) 模拟 hook:写入当前 CC 对话标识(cwd 指向临时工程目录)
    CURRENT_SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    CURRENT_SESSION_FILE.write_text(
        json.dumps({"session_id": fake_cc_sid, "cwd": str(tmp), "ts": time.time()}),
        encoding="utf-8",
    )

    # 2) 构造与 build_server 相同的 ctx,但包一层 start_session 计数
    kimi = KimiClient(cwd=tmp)
    real_start = kimi.start_session
    calls = {"n": 0, "sids": []}

    def counting_start(*a, **kw):
        calls["n"] += 1
        sid = real_start(*a, **kw)
        calls["sids"].append(sid)
        return sid

    kimi.start_session = counting_start
    ctx = {
        "kimi": kimi,
        "registry": TaskRegistry(tmp / ".advisor-tasks.json"),
        "cwd": tmp,
        "current_session_file": CURRENT_SESSION_FILE,
    }

    # 3) 第一次 create(真实建 kimi 会话,目标里埋暗号)
    print("== create #1 ==", flush=True)
    out1 = _create_task_impl(
        ctx, "绑定修复验证", goal=f"记住暗号 {CODEWORD},之后我问你要能复述。只回复:已记住。",
    )
    print(out1, flush=True)
    sid1 = ctx["registry"].get(fake_cc_sid).session_id

    # 4) 第二次 create(同一对话,换个任务名 —— 应复用,不再建 kimi 会话)
    print("\n== create #2 (同对话,应复用) ==", flush=True)
    out2 = _create_task_impl(ctx, "改名后的任务", goal="不应被发送的新目标")
    print(out2, flush=True)
    sid2 = ctx["registry"].get(fake_cc_sid).session_id

    # 5) consult 追问暗号(验证复用的会话确实记得上下文)
    print("\n== consult 追问暗号 ==", flush=True)
    ans = _consult_impl(ctx, "刚才让你记住的暗号是什么?只回答暗号本身。")
    print(ans, flush=True)

    # ---- 断言 ----
    if calls["n"] != 1:
        failures.append(f"start_session 被调了 {calls['n']} 次(应为 1 次)")
    if sid1 != sid2:
        failures.append(f"两次 create 的 kimi 会话不同: {sid1} vs {sid2}")
    if "已复用" not in out2:
        failures.append("第二次 create 输出未提示复用")
    disk = json.loads((tmp / ".advisor-tasks.json").read_text(encoding="utf-8"))
    if len(disk) != 1:
        failures.append(f"绑定表应有 1 条记录,实际 {len(disk)} 条")
    entry = disk.get(fake_cc_sid)
    if not entry or entry["task_name"] != "改名后的任务":
        failures.append(f"任务名未更新: {entry}")
    if CODEWORD not in ans:
        failures.append(f"consult 未复述出暗号 {CODEWORD}(会话记忆存疑): {ans[:200]}")

finally:
    # 恢复现场:原 hook 文件还原,临时目录删除
    if orig_hook is not None:
        CURRENT_SESSION_FILE.write_text(orig_hook, encoding="utf-8")
    else:
        CURRENT_SESSION_FILE.unlink(missing_ok=True)
    shutil.rmtree(tmp, ignore_errors=True)

print("\n===== 结论 =====")
if failures:
    for f in failures:
        print("FAIL:", f)
    sys.exit(1)
print(f"PASS: 同一对话 create 两次复用同一 kimi 会话({sid1}),start_session 仅调 1 次,consult 记得暗号 {CODEWORD}")
