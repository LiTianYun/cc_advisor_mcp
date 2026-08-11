# advisor-mcp

Claude Code(便宜执行者)通过 MCP 指挥 kimi code CLI(贵顾问 · 任务级会话记忆)在
蓝图 / 破局 / 验收三唤醒点把关。省钱:贵模型只在关键点进场。

## 架构

```
Claude Code (DeepSeek · 执行者)
   │ stdio MCP
   ▼
advisor-mcp server · 绑定表 <cwd>/.advisor-tasks.json
   │ kimi -S <session_id> -p <msg> --output-format stream-json
   ▼
kimi 会话 (~/.kimi-code/sessions/ · 任务级记忆)
```

## 安装

```bash
cd cc_advisor_mcp
python -m pip install -e ".[dev]"
python -m advisor_mcp.install_agent   # 装顾问人格到 ~/.kimi-code/agents/advisor-mcp/
```

## 接线(在你的目标工程里)

1. Claude Code 的 MCP 配置指向本 server:`advisor-mcp`(stdio;`cwd` 设为你的工程目录)
2. 把 `templates/CLAUDE.md` 的内容并入你的项目 CLAUDE.md(纪律 ①)
3. 把 `templates/commands/*.md` 复制到你的 `.claude/commands/`(纪律 ② · /advisor /blueprint /review)
4. 把 `templates/settings.json` 并入你的 `.claude/settings.json`(纪律 ③ · ask 权限)

## 工具

| 工具 | 作用 |
|---|---|
| advisor_create_task | 开任务:建 kimi 顾问会话(agent=advisor-mcp)+ 绑定 task_id(中文短名) |
| advisor_consult | 续聊;mode 可选 blueprint/unstick/review(自动带指令前缀) |
| advisor_list_tasks | 列出绑定(查询免确认) |
| advisor_close_task | 标记完成 |

## 手动验证矩阵(验收标准)

| # | 场景 | 预期 |
|---|---|---|
| 1 | create → consult 两次 | 第二次顾问记得第一轮上下文(跨轮记忆) |
| 2 | consult(mode=blueprint) | 输出为施工单结构(清单/禁区/顺序/验收标准) |
| 3 | 同名 create | 拒绝并提示复用 |
| 4 | server 重启后 list_tasks | 绑定恢复,consult 继续可用 |
| 5 | 其他工程裸跑 `kimi` | 行为不变(advisor-mcp agent 不影响 default) |
| 6 | `/blueprint` slash command | 完整流程走通(create→consult→执行) |
| 7 | CC 中调用 advisor_consult | ask 权限弹窗出现,批准才执行 |
| 8 | `kimi doctor` | agent 发现顺序确认 advisor-mcp 无冲突 |

## 已知取舍

- `kimi -p` 无权限位:顾问会话能改文件,靠人格指令 + CC 纪律约束(设计决策 C)
- stream-json 无 reasoning 事件:顾问"思考过程"不可转发,在场感只到工具动作粒度
