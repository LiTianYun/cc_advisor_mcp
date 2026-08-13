"""对话注册表:CC 对话 session_id → kimi 会话 的绑定,JSON 落盘持久化。

对话级绑定:一个 CC 对话(由 UserPromptSubmit hook 写入的 session_id 标识)
对应一个 kimi 顾问会话;同一对话内多次 create 复用同一 kimi 会话
(上下文延续省 token),显式 force_new 才新开。

多进程安全:同工程多窗口 = 多个 server 进程共享同一张绑定表。所有写操作
(create/close/touch/update_kimi_session)在文件锁(<path>.lock,msvcrt/fcntl)
内先重读磁盘再修改,避免各自内存缓存全量覆盖写互相冲掉对方记录。
"""
import contextlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterator

# 归档键前缀:closed:<cc_sid>#<created_at> —— 保留历史记录与旧 kimi sid(可回看)
ARCHIVE_PREFIX = "closed:"


@contextlib.contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """跨进程文件锁(锁文件 <path>.lock):Windows 用 msvcrt,其余平台用 fcntl。

    进程退出/被杀时 OS 自动释放锁,残留的 .lock 文件不阻塞后续加锁。
    """
    lock_path = Path(str(path) + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    try:
        if os.name == "nt":
            import msvcrt
            os.write(fd, b" ")  # 锁文件至少 1 字节,否则 locking 越界抛 OSError
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)  # 阻塞等锁(每秒重试,10 次后 OSError)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if os.name == "nt":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@dataclass
class TaskEntry:
    """一条绑定记录:CC 对话 id ↔ kimi 会话 id + 会话名(展示用)。"""
    cc_session_id: str
    task_name: str
    session_id: str        # kimi 会话 id
    created_at: str
    status: str = "active"   # active | closed(归档键下保留历史)
    last_used: str = ""
    goal: str = ""           # 任务目标(会话失效重建时回喂背景)


class TaskRegistry:
    """绑定表:以 cc_session_id 为键,落盘 JSON,server 重启可恢复。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        # 绑定表父目录可能尚不存在(如工程根下 .agent/):先创建,
        # 锁文件(os.open)与落盘(tmp.replace)都依赖父目录存在
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._tasks: dict[str, TaskEntry] = {}
        self._load()

    def _load(self) -> None:
        """读取绑定表;文件损坏时备份原文件后从空表开始。"""
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            try:
                self._path.rename(self._path.with_suffix(".json.bak"))
            except Exception:
                pass
            return
        for cc_sid, d in raw.items():
            self._tasks[cc_sid] = TaskEntry(**d)

    def _reload(self) -> None:
        """锁内重读磁盘,把其他进程写入的记录并进内存视图(防覆盖丢失)。"""
        self._load()

    def _save(self) -> None:
        """把绑定表原子写回磁盘(先写临时文件再替换)。"""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({k: asdict(v) for k, v in self._tasks.items()},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        tmp.replace(self._path)

    def _touch_unlocked(self, cc_session_id: str) -> None:
        """更新最后使用时间(锁内调用,不再单独加锁);记录不存在时静默跳过。"""
        entry = self._tasks.get(cc_session_id.strip())
        if entry:
            entry.last_used = time.strftime("%Y-%m-%dT%H:%M:%S")

    def create(self, cc_session_id: str, task_name: str,
               kimi_session_id: str | None = None, goal: str = "") -> TaskEntry:
        """登记绑定或对话内复用(锁内重读再写)。

        - 该 CC 对话已有 active 绑定 → 复用:仅改名/更新 goal,不换 kimi 会话
          (kimi_session_id 传不传都一样,省一次 start_session)
        - 已有 closed 绑定 → 旧记录归档到 closed:<cc_sid>#<created_at>(保留
          旧 kimi sid 可回看),新记录正常登记
        - 无绑定 → 新建记录(需 kimi_session_id)
        """
        cc_sid = cc_session_id.strip()
        name = task_name.strip()
        if not cc_sid:
            raise ValueError("cc_session_id 不能为空")
        if not name:
            raise ValueError("task_name 不能为空")
        with _file_lock(self._path):
            self._reload()
            existing = self._tasks.get(cc_sid)
            if existing is not None and existing.status == "active":
                # 对话级复用:同一对话内改名,不换 kimi 会话(上下文延续)
                existing.task_name = name
                if goal.strip():
                    existing.goal = goal.strip()
                self._touch_unlocked(cc_sid)
                self._save()
                return existing
            if existing is not None and existing.status == "closed":
                # 归档旧记录(保留旧 kimi sid 供回看),新记录用原键
                self._tasks[f"{ARCHIVE_PREFIX}{cc_sid}#{existing.created_at}"] = existing
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            entry = TaskEntry(cc_session_id=cc_sid, task_name=name,
                              session_id=kimi_session_id or "", created_at=now,
                              last_used=now, goal=goal.strip())
            self._tasks[cc_sid] = entry
            self._save()
            return entry

    def get(self, cc_session_id: str) -> TaskEntry | None:
        """按 CC 对话 id 查绑定(当前记录);不存在返回 None。"""
        return self._tasks.get(cc_session_id.strip())

    def find_by_name(self, task_name: str) -> TaskEntry | None:
        """按会话名查绑定(显式 task_id 场景);同名多条时优先 active。"""
        name = task_name.strip()
        best: TaskEntry | None = None
        for e in self._tasks.values():
            if e.task_name == name:
                if e.status == "active":
                    return e
                best = best or e
        return best

    def touch(self, cc_session_id: str) -> None:
        """更新最后使用时间(consult 后调用);锁内重读再写。"""
        with _file_lock(self._path):
            self._reload()
            self._touch_unlocked(cc_session_id)
            self._save()

    def update_kimi_session(self, cc_session_id: str, new_session_id: str) -> bool:
        """顾问会话失效重建后更新 kimi session_id(锁内重读再写)。

        仅更新 active 记录;目标对话不存在或已关闭返回 False。
        """
        cc_sid = cc_session_id.strip()
        with _file_lock(self._path):
            self._reload()
            entry = self._tasks.get(cc_sid)
            if entry is None or entry.status != "active":
                return False
            entry.session_id = new_session_id
            self._save()
            return True

    def list_tasks(self) -> list[dict]:
        """全部绑定(含归档,按创建时间倒序),dict 供 JSON 序列化。"""
        items = [asdict(e) for e in self._tasks.values()]
        items.sort(key=lambda d: d["created_at"], reverse=True)
        return items

    def close(self, cc_session_id: str) -> bool:
        """标记该对话绑定完成(锁内重读再写);不存在返回 False。"""
        cc_sid = cc_session_id.strip()
        with _file_lock(self._path):
            self._reload()
            entry = self._tasks.get(cc_sid)
            if not entry:
                return False
            entry.status = "closed"
            self._save()
            return True
