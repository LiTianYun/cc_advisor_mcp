"""advisor-mcp:Claude Code ↔ kimi code CLI(顾问)的 MCP server。

工具:advisor_create_task / advisor_consult / advisor_list_tasks / advisor_close_task。
对话级绑定:CC 对话 session_id(UserPromptSubmit hook 写入的
~/.claude/advisor-current-session.json)→ kimi 会话;绑定表落盘在启动 cwd 的
.advisor-tasks.json(按工程隔离)。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from advisor_mcp.kimi_client import KimiClient
from advisor_mcp.prompts import ADVISOR_AGENT_NAME, build_consult_message
from advisor_mcp.task_registry import TaskEntry, TaskRegistry

DISCIPLINE_HINT = (
    "顾问贵,只在三唤醒点进场:开工前出蓝图(blueprint)/ 连续失败破局(unstick)/ 交付前验收(review)。"
    "执行是你(主对话)的活。同一对话内咨询默认走当前绑定,直接 consult 即可;"
    "开新顾问会话才需要 create(默认复用当前会话,force_new 才新开)。"
)

CURRENT_SESSION_FILE = Path.home() / ".claude" / "advisor-current-session.json"


def _current_cc_session(ctx: dict) -> str | None:
    """读 hook 维护的当前 CC 对话标识;hook 文件里的 cwd 与 server 工作目录一致才认。"""
    path = ctx["current_session_file"]
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    try:
        same_cwd = Path(d.get("cwd", "")).resolve() == Path(ctx["cwd"]).resolve()
    except Exception:
        same_cwd = False
    return d.get("session_id") if same_cwd else None


def build_server(cwd: Path | None = None) -> FastMCP:
    """构造 server:注入真实 kimi client 与绑定表(单测直接调 _impl 函数不走 MCP 层)。"""
    cwd = Path(cwd) if cwd else Path.cwd()
    ctx: dict[str, Any] = {
        "kimi": KimiClient(cwd=cwd),
        "registry": TaskRegistry(cwd / ".advisor-tasks.json"),
        "cwd": cwd,
        "current_session_file": CURRENT_SESSION_FILE,
    }
    mcp = FastMCP("advisor-mcp")

    @mcp.tool()
    def advisor_create_task(task_name: str, goal: str, context: str = "", force_new: bool = False) -> str:
        """登记当前对话的顾问咨询:已有绑定则复用(改名),force_new=True 才新开 kimi 会话。task_name 用中文短名。"""
        return _create_task_impl(ctx, task_name, goal, context, force_new)

    @mcp.tool()
    def advisor_consult(message: str, mode: str = "", task_id: str = "") -> str:
        """向顾问发消息(默认当前对话的绑定会话,顾问记得上文)。mode 可选:blueprint 出施工单 / unstick 破局 / review 验收。task_id 可显式指定其他会话。"""
        return _consult_impl(ctx, message, mode, task_id)

    @mcp.tool()
    def advisor_list_tasks() -> str:
        """列出本工程的顾问会话绑定(会话名 / 状态 / kimi 会话)。"""
        return _list_impl(ctx)

    @mcp.tool()
    def advisor_close_task(task_id: str = "") -> str:
        """标记当前对话(或 task_id 指定)的顾问会话完成,会话保留在 kimi 侧可回看。"""
        return _close_impl(ctx, task_id)

    return mcp


def _create_task_impl(ctx: dict, task_name: str, goal: str, context: str = "",
                      force_new: bool = False) -> str:
    """建顾问会话或对话内复用:已有 active 绑定且不 force_new → 改名复用,不调 kimi。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    cc_sid = _current_cc_session(ctx)
    if not cc_sid:
        raise ValueError(
            "读不到当前 CC 对话标识 · 需要 UserPromptSubmit hook 维护 "
            "~/.claude/advisor-current-session.json(见 README 全局安装步骤)"
        )
    entry = reg.get(cc_sid)
    if entry is not None and entry.status == "active" and not force_new:
        # 对话级复用:同一对话内改名即可,不新建 kimi 会话(省一次 start_session)
        new: TaskEntry = reg.create(cc_sid, task_name)
        return (
            f"✅ 已复用当前对话的顾问会话,任务名更新为【{new.task_name}】\n"
            f"顾问记得本对话全部上下文,直接 advisor_consult 即可。\n"
            f"纪律:{DISCIPLINE_HINT}"
        )
    parts = [goal.strip()]
    if context.strip():
        parts.append(f"【补充背景】\n{context.strip()}")
    kimi_sid = kimi.start_session(agent=ADVISOR_AGENT_NAME, goal="\n\n".join(parts))
    entry = reg.create(cc_sid, task_name, kimi_sid)
    return (
        f"✅ 顾问会话已创建:【{entry.task_name}】· kimi 会话 {entry.session_id[:20]}…\n"
        f"后续咨询直接 advisor_consult(默认走本对话绑定,顾问记得上下文)。\n"
        f"纪律:{DISCIPLINE_HINT}"
    )


def _resolve_entry(ctx: dict, task_id: str) -> TaskEntry | None:
    """定位绑定记录:task_id 显式指定按会话名找;缺省用当前对话绑定。"""
    reg: TaskRegistry = ctx["registry"]
    if task_id.strip():
        return reg.find_by_name(task_id)
    cc_sid = _current_cc_session(ctx)
    return reg.get(cc_sid) if cc_sid else None


def _consult_impl(ctx: dict, message: str, mode: str = "", task_id: str = "") -> str:
    """续聊:定位绑定 → 拼 mode 前缀 → 调 kimi → 返回文本 + 动作摘要。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    entry = _resolve_entry(ctx, task_id)
    if entry is None or entry.status == "closed":
        raise ValueError("没有可用顾问绑定 · 先 advisor_create_task 建立(默认复用当前对话)")
    payload = build_consult_message(message, mode)
    res = kimi.consult(entry.session_id, payload)
    reg.touch(entry.cc_session_id)
    lines = [res["text"] or "(顾问没有输出)"]
    if res.get("actions"):
        acts = " · ".join(f"{a['name']}{'✓' if a['ok'] else '✗'}" for a in res["actions"])
        lines.append(f"_顾问动作: {acts}_")
    return "\n\n".join(lines)


def _list_impl(ctx: dict) -> str:
    """列出本工程绑定表(会话名 / 状态 / kimi 会话前缀 / 创建时间)。"""
    reg: TaskRegistry = ctx["registry"]
    items = reg.list_tasks()
    if not items:
        return "(还没有绑定 · 用 advisor_create_task 建第一个)"
    rows = [
        f"- 【{d['task_name']}】 {d['status']} · kimi {d['session_id'][:20]}… · 创建 {d['created_at']}"
        for d in items
    ]
    return "顾问会话绑定:\n" + "\n".join(rows)


def _close_impl(ctx: dict, task_id: str = "") -> str:
    """关闭绑定(会话保留在 kimi 侧可回看);缺省关闭当前对话绑定。"""
    reg: TaskRegistry = ctx["registry"]
    entry = _resolve_entry(ctx, task_id)
    if entry is None:
        raise ValueError("没有可关闭的绑定 · 用 advisor_list_tasks 查看现有绑定")
    reg.close(entry.cc_session_id)
    return f"✅ 已关闭:【{entry.task_name}】· 会话保留在 kimi 侧可回看"


def main() -> None:
    """stdio 入口(Claude Code MCP 配置指向它)。"""
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
