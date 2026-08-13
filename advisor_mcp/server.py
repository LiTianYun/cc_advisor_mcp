"""advisor-mcp:Claude Code ↔ kimi code CLI(顾问)的 MCP server。

工具:advisor_create_task / advisor_consult(异步) / advisor_poll / advisor_list_tasks / advisor_close_task。
对话级绑定:CC 对话 session_id(UserPromptSubmit hook 写入的
~/.claude/advisor-current-session-<cwd_hash>-<sid8>.json)→ kimi 会话;
绑定表落盘在启动 cwd 的 .agent/advisor-tasks.json(按工程隔离,目录不存在自动创建)。

多窗口:每个 CC 窗口的 hook 按事件 cwd hash + 会话前 8 位写各自文件,互不覆盖;
server glob 全部候选文件,按文件内容里的 cwd 是否与 server 同工程(祖先/后代)过滤,
取 mtime 最新的那个作为当前对话标识 —— 崩溃残留的旧文件 mtime 必然最旧,不会当选,
无需额外超时机制;子目录(build 等)窗口写出的文件,工程根目录的 server 也能认领。

自动绑定:consult 无需先 create —— 有绑定(当前对话 ↔ kimi 会话)直接续聊;
没有就自动建新 kimi 会话(goal=消息,建会话与首答一次完成)并记录绑定。
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from advisor_mcp.kimi_client import KimiClient, KimiError, SessionLostError
from advisor_mcp.prompts import ADVISOR_AGENT_NAME, build_consult_message
from advisor_mcp.task_registry import TaskEntry, TaskRegistry

DISCIPLINE_HINT = (
    "顾问贵,只在三唤醒点进场:开工前出蓝图(blueprint)/ 连续失败破局(unstick)/ 交付前验收(review)。"
    "执行是你(主对话)的活。直接 consult 即可:有绑定自动续聊,无绑定自动开新会话;"
    "显式改名/重开会话(force_new)才需要 create。"
)

# hook 会话标识文件目录(与 templates/hook.py 保持一致)
CURRENT_SESSION_DIR = Path.home() / ".claude"


@dataclass
class ConsultTask:
    """一次异步咨询任务的状态(进程内,随 server 生命周期)。"""
    task_id: str
    status: str = "running"      # running | done | failed
    result: str = ""
    error: str = ""
    started_at: float = field(default_factory=time.time)


def _session_key(cwd: Path) -> str:
    """规范化 cwd 的 hash(hook 与 server 算法必须一致,大小写/尾分隔符不敏感)。"""
    return hashlib.sha256(os.path.normcase(str(Path(cwd).resolve())).encode("utf-8")).hexdigest()[:8]


def _session_file_for(cwd: Path, session_id: str = "") -> Path:
    """定位某窗口(或 legacy 无后缀)的会话标识文件,与 hook 端算法一致。"""
    name = f"advisor-current-session-{_session_key(cwd)}"
    if session_id:
        name += f"-{session_id[:8]}"
    return CURRENT_SESSION_DIR / f"{name}.json"


def _same_project(a: Path, b: Path) -> bool:
    """两个路径互为祖先/后代即视为同一工程。

    覆盖「hook 事件 cwd 是工程子目录(如 build/Desktop_Qt_...-Release)」的窗口:
    server 在工程根,cwd hash 前缀对不上,但会话文件内容里记录的 cwd 仍属本工程。
    """
    ra, rb = Path(a).resolve(), Path(b).resolve()
    return ra == rb or ra in rb.parents or rb in ra.parents


def _session_files_for(cwd: Path, session_dir: Path) -> list[Path]:
    """本工程的全部候选会话标识文件(按 mtime 最新在前)。

    不 glob cwd hash 前缀(那会漏掉子目录窗口写出的文件),而是 glob 全部候选,
    按文件内容里记录的 cwd 与 server cwd 是否同工程过滤 —— 跨工程文件不认。
    """
    matches: list[Path] = []
    for p in session_dir.glob("advisor-current-session-*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue  # 坏文件跳过,继续看下一个候选
        cwd_field = d.get("cwd") or ""
        if cwd_field and not _same_project(Path(cwd_field), cwd):
            continue  # 其他工程的窗口文件不认(防跨工程误绑)
        matches.append(p)

    def _mtime(p: Path) -> float:
        """取 mtime 用于排序;文件恰好被删时按 0 排(不会当选)。"""
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(matches, key=_mtime, reverse=True)


def _current_cc_session(ctx: dict) -> str | None:
    """读 hook 维护的当前 CC 对话标识:取 mtime 最新的候选文件(最近发言的窗口)。"""
    for path in _session_files_for(Path(ctx["cwd"]), Path(ctx["session_dir"])):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue  # 坏文件跳过,继续看下一个候选
        sid = d.get("session_id") or ""
        if sid:
            return sid
    return None


def build_server(cwd: Path | None = None) -> FastMCP:
    """构造 server:注入真实 kimi client 与绑定表(单测直接调 _impl 函数不走 MCP 层)。"""
    cwd = Path(cwd) if cwd else Path.cwd()
    ctx: dict[str, Any] = {
        "kimi": KimiClient(cwd=cwd),
        "registry": TaskRegistry(cwd / ".agent" / "advisor-tasks.json"),
        "cwd": cwd,
        "session_dir": CURRENT_SESSION_DIR,
        "tasks": {},
        "task_counter": itertools.count(1),
    }
    mcp = FastMCP("advisor-mcp")

    @mcp.tool()
    def advisor_create_task(task_name: str, goal: str, context: str = "", force_new: bool = False) -> str:
        """登记当前对话的顾问咨询:已有绑定则复用(改名),force_new=True 才新开 kimi 会话。task_name 用中文短名。"""
        return _create_task_impl(ctx, task_name, goal, context, force_new)

    @mcp.tool()
    def advisor_consult(message: str, mode: str = "", task_id: str = "") -> str:
        """发起咨询(异步):立即返回任务号,用 advisor_poll 查结果。mode 可选:blueprint 出施工单 / unstick 破局 / review 验收。task_id 可显式指定其他会话。"""
        return _consult_impl(ctx, message, mode, task_id)

    @mcp.tool()
    def advisor_poll(task_id: str) -> str:
        """查询咨询任务状态:⏳ 运行中(已耗时)/ ✅ 结果 / ❌ 失败。"""
        return _poll_impl(ctx, task_id)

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
        # 找不到时列出候选文件现状,便于自查(hook 未跑/事件 cwd 异于本工程/全部过期)
        hints = []
        for p in sorted(Path(ctx["session_dir"]).glob("advisor-current-session-*.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            try:
                age = int(time.time() - float(d.get("ts") or 0))
            except ValueError:
                age = -1
            hints.append(f"{p.name}(cwd={d.get('cwd') or '?'},ts={age}s前)")
        hint = "候选文件:\n" + "\n".join(hints) if hints else "无任何会话标识文件"
        raise ValueError(
            "读不到当前 CC 对话标识 · 需要 UserPromptSubmit hook 维护 "
            f"~/.claude/advisor-current-session-<cwd_hash>[-<sid8>].json\n{hint}\n"
            "(见 README 全局安装步骤)"
        )
    entry = reg.get(cc_sid)
    if entry is not None and entry.status == "active" and not force_new:
        # 对话级复用:同一对话内改名即可,不新建 kimi 会话(省一次 start_session)
        new: TaskEntry = reg.create(cc_sid, task_name, goal=goal)
        return (
            f"✅ 已复用当前对话的顾问会话,任务名更新为【{new.task_name}】\n"
            f"顾问记得本对话全部上下文,直接 advisor_consult 即可。\n"
            f"纪律:{DISCIPLINE_HINT}"
        )
    parts = [goal.strip()]
    if context.strip():
        parts.append(f"【补充背景】\n{context.strip()}")
    started = kimi.start_session(agent=ADVISOR_AGENT_NAME, goal="\n\n".join(parts))
    entry = reg.create(cc_sid, task_name, started["session_id"], goal="\n\n".join(parts))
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


def _relink_session(ctx: dict, entry: TaskEntry) -> TaskEntry:
    """顾问会话失效重建:以持久化 goal 为目标开新会话,更新绑定表并返回新记录。

    原 kimi 会话已不可用,新会话不带历史 → goal 里注明"前情丢失",让顾问知道。
    """
    kimi: KimiClient = ctx["kimi"]
    reg: TaskRegistry = ctx["registry"]
    goal = entry.goal or entry.task_name
    started = kimi.start_session(
        agent=ADVISOR_AGENT_NAME,
        goal=f"【会话重建】原顾问会话已失效,前情丢失。任务:{goal}",
    )
    reg.update_kimi_session(entry.cc_session_id, started["session_id"])
    new_entry = reg.get(entry.cc_session_id)
    if new_entry is None:
        raise ValueError("会话重建后绑定表丢失 · 请重新 advisor_create_task")
    return new_entry


def _run_consult(ctx: dict, entry: TaskEntry, payload: str, task: ConsultTask) -> None:
    """后台线程执行 kimi 咨询,结果/错误写回任务状态(不抛异常,防线程静默死)。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    rebuilt = False
    try:
        try:
            res = kimi.consult(entry.session_id, payload)
        except SessionLostError:
            # 顾问会话已失效:重建并重试一次(原上下文丢失,goal 回喂背景)
            entry = _relink_session(ctx, entry)
            res = kimi.consult(entry.session_id, payload)
            rebuilt = True
        reg.touch(entry.cc_session_id)
        lines = [res["text"] or "(顾问没有输出)"]
        if rebuilt:
            lines.append(
                "⚠ 顾问会话曾失效,已自动重建(原上下文丢失,顾问按任务目标重新开局)"
            )
        if res.get("actions"):
            acts = " · ".join(f"{a['name']}{'✓' if a['ok'] else '✗'}" for a in res["actions"])
            lines.append(f"_顾问动作: {acts}_")
        task.result = "\n\n".join(lines)
        task.status = "done"
    except KimiError as e:
        task.status = "failed"
        task.error = str(e)
    except Exception as e:  # 兜底:任何意外错误都落到任务状态,不吞也不炸线程
        task.status = "failed"
        task.error = f"{type(e).__name__}: {e}"


def _consult_impl(ctx: dict, message: str, mode: str = "", task_id: str = "") -> str:
    """发起异步咨询:同步校验 mode 与当前对话标识,提交后台线程,立即返回任务号。

    有绑定自动续聊;无绑定自动开新 kimi 会话并记录(建会话与首答一次完成)。
    深咨询可能超过 CC 的工具调用观察点,异步化让主对话先去干别的,
    用 advisor_poll 轮询结果。
    """
    payload = build_consult_message(message, mode)  # mode 非法在这里抛(提交前快速失败)
    entry = _resolve_entry(ctx, task_id)
    n = next(ctx["task_counter"])
    task = ConsultTask(task_id=f"t{n}")
    ctx["tasks"][task.task_id] = task
    if entry is None or entry.status == "closed":
        # 无可用绑定:自动新建 kimi 会话(goal=消息,首答即咨询结果),需当前对话标识
        cc_sid = _current_cc_session(ctx)
        if not cc_sid:
            del ctx["tasks"][task.task_id]
            raise ValueError(
                "读不到当前 CC 对话标识 · 需要 UserPromptSubmit hook 维护 "
                "~/.claude/advisor-current-session-<cwd_hash>[-<sid8>].json(见 README 安装步骤)"
            )
        threading.Thread(target=_run_auto_consult, args=(ctx, cc_sid, payload, task), daemon=True).start()
        return f"⏳ 咨询已发起 #{task.task_id}(自动建会话)· 顾问思考中,用 advisor_poll('{task.task_id}') 查结果"
    threading.Thread(target=_run_consult, args=(ctx, entry, payload, task), daemon=True).start()
    return f"⏳ 咨询已发起 #{task.task_id} · 顾问思考中,用 advisor_poll('{task.task_id}') 查结果"


def _run_auto_consult(ctx: dict, cc_sid: str, payload: str, task: ConsultTask) -> None:
    """后台线程:自动建 kimi 会话(goal=消息)拿首答,记录绑定,结果写回任务。"""
    reg: TaskRegistry = ctx["registry"]
    kimi: KimiClient = ctx["kimi"]
    try:
        started = kimi.start_session(agent=ADVISOR_AGENT_NAME, goal=payload)
        # 绑定记录:task_name 取消息前 12 字(短),goal 持久化供会话失效时重建
        entry = reg.create(cc_sid, (payload or "顾问咨询")[:12], started["session_id"], goal=payload)
        reg.touch(entry.cc_session_id)
        lines = [started["text"] or "(顾问没有输出)"]
        if started.get("actions"):
            acts = " · ".join(f"{a['name']}{'✓' if a['ok'] else '✗'}" for a in started["actions"])
            lines.append(f"_顾问动作: {acts}_")
        lines.append("🆕 已自动新建顾问会话并记录绑定,下次 consult 自动续聊")
        task.result = "\n\n".join(lines)
        task.status = "done"
    except KimiError as e:
        task.status = "failed"
        task.error = str(e)
    except Exception as e:  # 兜底:任何意外错误都落到任务状态,不吞也不炸线程
        task.status = "failed"
        task.error = f"{type(e).__name__}: {e}"


def _poll_impl(ctx: dict, task_id: str) -> str:
    """查询咨询任务:运行中(已耗时)/ 完成(结果)/ 失败(错误)。"""
    task: ConsultTask | None = ctx["tasks"].get(task_id.strip())
    if task is None:
        raise ValueError(
            f"任务不存在: {task_id} · 任务表只存当前 server 进程发起的咨询,重启后需重新发起"
        )
    if task.status == "running":
        return f"⏳ 顾问仍在思考(已 {int(time.time() - task.started_at)}s)· 稍后再 poll"
    if task.status == "failed":
        return f"❌ 咨询失败: {task.error}"
    return task.result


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
