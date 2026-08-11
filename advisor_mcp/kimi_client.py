"""kimi code CLI 子进程封装:创建会话 + 续聊,stream-json 解析。

调用形态(实测验证 2026-08-11 · kimi 0.34.0):
  - 创建会话: kimi --agent <agent> -p <goal> --output-format stream-json
      (--agent 与 -S 互斥 · 创建时不带 session;session_id 从 session.resume_hint 提取)
  - 续聊:     kimi -S <session_id> -p <message> --output-format stream-json
"""
import json
import shutil
import subprocess
from pathlib import Path
from typing import Optional


class KimiError(Exception):
    """kimi CLI 调用失败(找不到命令 / 非零退出 / 无 session_id / 超时)。"""


class KimiClient:
    """封装 kimi 子进程调用,返回解析后的结果。"""

    def __init__(self, kimi_bin: Optional[str] = None, cwd: Optional[Path] = None,
                 timeout_sec: int = 600) -> None:
        # Windows 上 kimi 可能是 .cmd shim · 用 shutil.which 解析真实可执行名
        self._bin = kimi_bin or shutil.which("kimi") or "kimi"
        self._cwd = Path(cwd) if cwd else Path.cwd()
        self._timeout = timeout_sec

    def _run(self, args: list[str]) -> str:
        """跑 kimi 子进程,返回 stdout;找不到命令/超时/非零退出抛 KimiError。"""
        try:
            proc = subprocess.run(
                [self._bin, *args],
                cwd=str(self._cwd),
                capture_output=True,
                text=True,
                # Windows 默认 cp936 解不了 kimi 的 UTF-8 JSON · 显式 UTF-8 不依赖调用方 -X utf8
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout,
            )
        except FileNotFoundError:
            raise KimiError(f"找不到 kimi 命令: {self._bin} · 请确认已安装并登录") from None
        except subprocess.TimeoutExpired:
            raise KimiError(f"kimi 超时({self._timeout}s)") from None
        if proc.returncode != 0:
            raise KimiError(f"kimi 退出码 {proc.returncode}: {(proc.stderr or proc.stdout or '')[:300]}")
        return proc.stdout or ""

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

    def start_session(self, agent: str, goal: str) -> str:
        """创建带 agent 身份的新会话,返回 session_id。

        --agent 与 -S 互斥 → 不指定 session id,让 kimi 自建;
        session_id 从输出的 session.resume_hint 事件提取。
        """
        out = self._run(["--agent", agent, "-p", goal, "--output-format", "stream-json"])
        for evt in self._parse_events(out):
            if evt.get("role") == "meta" and evt.get("type") == "session.resume_hint":
                sid = evt.get("session_id", "")
                if sid:
                    return sid
        raise KimiError("kimi 未返回 session_id · 无法建立任务绑定")

    def consult(self, session_id: str, message: str) -> dict:
        """在指定会话续聊,返回 {text, actions}。

        text:    最终 assistant 文本拼接
        actions: 工具动作摘要 [{name, ok, result}] · ok 等 role=tool 事件回填
        """
        out = self._run(["-S", session_id, "-p", message, "--output-format", "stream-json"])
        events = self._parse_events(out)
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
                    node["ok"] = not content.lstrip().startswith(("Error", "error", "❌"))
                    node["result"] = content[:150]
        return {"text": "\n\n".join(text_parts), "actions": actions}
