---
description: 请顾问(kimi 贵模型)介入当前任务
---
用户需要顾问介入:{{$ARGUMENTS}}。本对话的顾问会话绑定由 advisor_create_task 管理
(默认复用当前会话,上下文延续)。advisor_consult 是异步的:发完消息立即返回任务号,
接着用 advisor_poll 取回结果(poll 免确认)。若想指定其他会话,先 advisor_list_tasks
查会话名再传 task_id。
