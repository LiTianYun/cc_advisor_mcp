"""提示词资产:三唤醒点 mode 前缀(consult 动态注入)。

人格提炼自 daemonkey-agent 的 replan.py 三套 system prompt
(agent_tools/replan.py:43-83)的公共骨架。
"""
ADVISOR_AGENT_NAME = "advisor-mcp"

MODE_PREFIX = {
    "blueprint": (
        "请出结构化施工单:改动清单(改哪个文件/大致区域/改成什么样,关键代码片段直接给)"
        "/禁区(哪些别碰)/顺序(先做什么后做什么)/验收标准(怎么算做完)"
        "/风险点(你最担心的1-3处+兜底)。具体到可直接执行,不要泛泛而谈。"
    ),
    "unstick": (
        "请先点明卡点的根因(当局者迷旁观者清),再给按顺序的具体破局方案——"
        "直接说先做A再做B。不要泛泛而谈。"
    ),
    "review": (
        "请严苛验收:先给 PASS/FAIL 结论,再对照目标逐条给证据(文件/行号/可跑的验证命令),"
        "列隐患,FAIL 就给出最少修复路径。别当老好人,但也别发明问题——证据说话。"
    ),
}


def build_consult_message(message: str, mode: str = "") -> str:
    """组装发给 kimi 的消息:mode 非空时前置对应指令前缀;非法 mode 抛 ValueError。"""
    mode = (mode or "").strip().lower()
    if not mode:
        return message
    if mode not in MODE_PREFIX:
        raise ValueError(f"mode 非法: {mode!r} (只认 blueprint / unstick / review)")
    return MODE_PREFIX[mode] + "\n\n" + message
