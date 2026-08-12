---
description: 请顾问(kimi 贵模型)介入当前任务
---
用户需要顾问介入:{{$ARGUMENTS}}。直接 advisor_consult 发起咨询(自动绑定:有会话
续聊,无会话自动建并记录,无需先 create)。consult 是异步的:发完消息立即返回任务号,
接着用 advisor_poll 取回结果(poll 免确认)。**poll 未完成期间只监控运行状态**:
不要读代码、不要改代码,顾问运行正常就等回复;有问题可继续向顾问提问。
若想指定其他会话,先 advisor_list_tasks 查会话名再传 task_id。
