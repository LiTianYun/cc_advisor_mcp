"""kimi code CLI 子进程封装:创建会话 + 续聊,stream-json 解析。

调用形态(实测验证 2026-08-11 · kimi 0.34.0):
  - 创建会话: kimi --agent <agent> -p <goal> --output-format stream-json
      (--agent 与 -S 互斥 · 创建时不带 session;session_id 从 session.resume_hint 提取)
  - 续聊:     kimi -S <session_id> -p <message> --output-format stream-json
  - 失效会话: 退出码 0,stdout 首行后跟 `error: failed to run prompt:
      Session "<id>" not found.`(实测) → 识别后抛 SessionLostError 供重建
"""
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

# 实测的失效会话错误形态(见模块 docstring)
SESSION_LOST_RE = re.compile(r'Session "[^"]+" not found')
# 首字节超时:kimi 长时间无任何输出时快速失败(默认 30s)
FIRST_BYTE_SEC = 30
# 总时长上限:None = 不设限(深咨询可跑任意久,顾问可能边读工程边想,曾实测被 600s 误杀;
# 挂死兜底靠首字节超时(30s 无输出即杀)+ 退出码)
TOTAL_SEC = None


class KimiError(Exception):
    """kimi CLI 调用失败(找不到命令 / 非零退出 / 无 session_id / 超时)。"""


class SessionLostError(KimiError):
    """目标 kimi 会话已失效(被清理/过期),需重建会话后重试。"""


class KimiClient:
    """封装 kimi 子进程调用,返回解析后的结果。"""

    def __init__(self, kimi_bin: Optional[str] = None, cwd: Optional[Path] = None,
                 timeout_sec: Optional[int] = TOTAL_SEC,
                 first_byte_sec: int = FIRST_BYTE_SEC) -> None:
        # Windows 上 kimi 可能是 .cmd shim · 用 shutil.which 解析真实可执行名
        self._bin = kimi_bin or shutil.which("kimi") or "kimi"
        self._cwd = Path(cwd) if cwd else Path.cwd()
        self._timeout = timeout_sec
        self._first_byte_sec = first_byte_sec

    def _run(self, args: list[str]) -> str:
        """跑 kimi 子进程,返回 stdout。

        双超时通道:Popen + 双读取线程,先等首字节(first_byte_sec,无输出即失败),
        再等总时长(timeout_sec,None=不设限);找不到命令/超时/非零退出抛 KimiError。
        """
        try:
            proc = subprocess.Popen(
                [self._bin, *args],
                cwd=str(self._cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                # Windows 默认 cp936 解不了 kimi 的 UTF-8 JSON · 显式 UTF-8 不依赖调用方 -X utf8
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError:
            raise KimiError(f"找不到 kimi 命令: {self._bin} · 请确认已安装并登录") from None
        out_lines: list[str] = []
        err_lines: list[str] = []
        first_event = threading.Event()  # 首行到达事件 · 首个字节超时判断

        def pump(pipe, sink):
            """逐行读管道到 sink,首行到达置 first_event(daemon,进程结束后随管道关闭退出)。"""
            try:
                for line in pipe:
                    sink.append(line)
                    first_event.set()
            except Exception:
                pass
            finally:
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass

        t1 = threading.Thread(target=pump, args=(proc.stdout, out_lines), daemon=True)
        t2 = threading.Thread(target=pump, args=(proc.stderr, err_lines), daemon=True)
        t1.start()
        t2.start()
        started = time.monotonic()
        if not first_event.wait(self._first_byte_sec):
            proc.kill()
            raise KimiError(f"kimi 首字节超时({self._first_byte_sec}s · 无任何输出)")
        try:
            # 首字节已到,剩余时间按总时长剩余计算(None = 不设限,等 kimi 自然结束)
            remaining = None if self._timeout is None else max(
                1, self._timeout - (time.monotonic() - started))
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise KimiError(f"kimi 超时({self._timeout}s)") from None
        t1.join(timeout=5)
        t2.join(timeout=5)
        # 逐行读取时行尾换行符被剥掉,必须用 \n 还原,否则多个 JSON 事件被挤成一行无法解析
        out = "\n".join(out_lines)
        err = "\n".join(err_lines)
        if proc.returncode != 0:
            raise KimiError(f"kimi 退出码 {proc.returncode}: {(err or out or '')[:300]}")
        return out

    def _parse_events(self, stdout: str) -> list[dict]:
        """stream-json 逐行解析成事件列表(坏行跳过)。"""
        events = []
        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except Exception:
                continue
        return events

    @staticmethod
    def _event_text(evt: dict) -> str:
        """事件里的文本内容(兼容 content 为分块 list 的 provider 变体)。"""
        content = evt.get("content")
        if isinstance(content, list):
            return "".join(b.get("text", "") for b in content if isinstance(b, dict))
        return str(content or "")

    def _extract_result(self, events: list[dict]) -> dict:
        """从事件列表提取 {text, actions}(consult 与 start_session 共用)。

        - text:    最终 assistant 文本拼接
        - actions: 工具动作摘要 [{name, ok, result}] · ok 优先取 tool 事件
          结构化 is_error 字段,缺省按内容前缀兜底
        """
        text_parts: list[str] = []
        actions: list[dict] = []
        pending: dict[str, dict] = {}  # tool_call_id → action 节点 · 等 tool 事件回填
        for evt in events:
            if evt.get("role") == "assistant":
                t = self._event_text(evt)
                if t.strip():
                    text_parts.append(t.strip())
                for tc in evt.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    action = {"name": fn.get("name", "?"), "ok": None, "result": ""}
                    actions.append(action)
                    tc_id = tc.get("id") or ""
                    if tc_id:
                        pending[tc_id] = action
            elif evt.get("role") == "tool":
                node = pending.pop(evt.get("tool_call_id", ""), None)
                content = self._event_text(evt)
                if node is not None:
                    # ok 判定:结构化 is_error 字段优先,缺省按内容前缀兜底(stream-json 无固定错误字段)
                    is_err = evt.get("is_error") is True
                    node["ok"] = not is_err and not content.lstrip().startswith(
                        ("Error", "error", "❌", "失败"))
                    node["result"] = content[:150]
        return {"text": "\n\n".join(text_parts), "actions": actions}

    def start_session(self, agent: str, goal: str) -> dict:
        """创建带 agent 身份的新会话,返回 {session_id, text, actions}。

        --agent 与 -S 互斥 → 不指定 session id,让 kimi 自建;
        session_id 从输出的 session.resume_hint 事件提取;text/actions 是本次
        创建的首答 —— 建会话与首次咨询一次完成,不重复调用。
        """
        out = self._run(["--agent", agent, "-p", goal, "--output-format", "stream-json"])
        events = self._parse_events(out)
        sid = ""
        for evt in events:
            if evt.get("role") == "meta" and evt.get("type") == "session.resume_hint":
                sid = evt.get("session_id", "")
                if sid:
                    break
        if not sid:
            raise KimiError("kimi 未返回 session_id · 无法建立任务绑定")
        res = self._extract_result(events)
        return {"session_id": sid, "text": res["text"], "actions": res["actions"]}

    def consult(self, session_id: str, message: str) -> dict:
        """在指定会话续聊,返回 {text, actions}。

        目标会话已失效(清理/过期)抛 SessionLostError,由调用方决定重建。
        """
        out = self._run(["-S", session_id, "-p", message, "--output-format", "stream-json"])
        if re.search(SESSION_LOST_RE, out):
            raise SessionLostError(f"顾问会话已失效:{session_id} · 需要重建")
        return self._extract_result(self._parse_events(out))
