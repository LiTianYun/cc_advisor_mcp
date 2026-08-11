"""advisor-mcp:Claude Code ↔ kimi code CLI(顾问)的 MCP server。

工具:advisor_create_task / advisor_consult / advisor_list_tasks / advisor_close_task。
绑定表落盘在启动 cwd 的 .advisor-tasks.json。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from advisor_mcp.kimi_client import KimiClient
from advisor_mcp.prompts import ADVISOR_AGENT_NAME, build_consult_message
from advisor_mcp.task_registry import TaskRegistry

DISCIPLINE_HINT = (
    "顾问贵,只在三唤醒点进场:开工前出蓝图(blueprint)/ 连续失败破局(unstick)/ 交付前验收(review)。"
    "执行是你(主对话)的活。同任务复用本 task_id 咨询;新任务才 create。"
)


def build_server(cwd: Path | None = None) -> FastMCP:
    """构造 server:注入真实 kimi client 与绑定表(单测直接调 _impl 函数不走 MCP 层)。"""
    cwd = Path(cwd) if cwd else Path.cwd()
    ctx: dict[str, Any] = {
        "kimi": KimiClient(cwd=cwd),
        "registry": TaskRegistry(cwd / ".advisor-tasks.json"),
    }
    mcp = FastMCP("advisor-mcp")

    @mcp.tool()
    def advisor_create_task(task_name: str, goal: str, context: str = "") -> str:
        """开新任务:建 kimi 顾问会话并绑定。task_name 用中文短名;同名任务已存在会报错(请复用)。"""
        return _create_task_impl(ctx, task_name, goal, context)

    @mcp.tool()
    def advisor_consult(task_id: str, message: str, mode: str = "") -> str:
        """向顾问发消息(同一任务续聊,顾问记得上文)。mode 可选:blueprint 出施工单 / unstick 破局 / review 验收。"""
        return _consult_impl(ctx, task_id, message, mode)

    @mcp.tool()
    def advisor_list_tasks() -> str:
        """列出本项目的任务绑定(中文名 / 会话 / 状态)。"""
        return _list_impl(ctx)

    @mcp.tool()
    def advisor_close_task(task_id: str) -> str:
        """标记任务完成(会话保留在 kimi 侧可回看)。"""
        return _close_impl(ctx, task_id)

    return mcp


def _create_task_impl(ctx: dict, task_name: str, goal: str, context: str = "") -> str:
    """建任务:建会话 + 登记绑定 + 返回纪律提示。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    parts = [goal.strip()]
    if context.strip():
        parts.append(f"【补充背景】\n{context.strip()}")
    session_id = kimi.start_session(agent=ADVISOR_AGENT_NAME, goal="\n\n".join(parts))
    entry = reg.create(task_name, session_id)
    reg.touch(task_name)
    return (
        f"✅ 任务已创建:【{entry.task_name}】· kimi 顾问会话 {entry.session_id[:20]}…\n"
        f"task_id 就是 {entry.task_name!r} · 后续咨询请带同一 task_id(顾问记得本文上下文)。\n"
        f"纪律:{DISCIPLINE_HINT}"
    )


def _consult_impl(ctx: dict, task_id: str, message: str, mode: str = "") -> str:
    """续聊:取绑定会话 → 拼 mode 前缀 → 调 kimi → 返回文本 + 动作摘要。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    entry = reg.get(task_id)
    if entry is None or entry.status == "closed":
        raise ValueError(f"任务不存在或已关闭: {task_id} · 用 advisor_create_task 新建")
    payload = build_consult_message(message, mode)
    res = kimi.consult(entry.session_id, payload)
    reg.touch(task_id)
    lines = [res["text"] or "(顾问没有输出)"]
    if res.get("actions"):
        acts = " · ".join(f"{a['name']}{'✓' if a['ok'] else '✗'}" for a in res["actions"])
        lines.append(f"_顾问动作: {acts}_")
    return "\n\n".join(lines)


def _list_impl(ctx: dict) -> str:
    """列出绑定表(中文名 / 状态 / 会话前缀 / 创建时间)。"""
    reg: TaskRegistry = ctx["registry"]
    items = reg.list_tasks()
    if not items:
        return "(还没有任务 · 用 advisor_create_task 建第一个)"
    rows = [
        f"- 【{d['task_name']}】 {d['status']} · {d['session_id'][:20]}… · 创建 {d['created_at']}"
        for d in items
    ]
    return "当前任务:\n" + "\n".join(rows)


def _close_impl(ctx: dict, task_id: str) -> str:
    """关闭任务(会话保留在 kimi 侧可回看)。"""
    reg: TaskRegistry = ctx["registry"]
    if reg.close(task_id):
        return f"✅ 任务已关闭: {task_id}"
    raise ValueError(f"任务不存在: {task_id}")


def main() -> None:
    """stdio 入口(Claude Code MCP 配置指向它)。"""
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
