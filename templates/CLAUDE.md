# 顾问纪律 (advisor-mcp)

kimi 是贵顾问,只在三唤醒点进场。执行是你(主对话)的活:

- ① 开工前:复杂工程任务动手前 → `advisor_create_task` + `advisor_consult(mode="blueprint")` 出施工单,照着做
- ② 破局:连续失败 2 次卡住 → `advisor_consult(mode="unstick")` 拿破局方案
- ③ 验收:有副作用任务交付前 → `advisor_consult(mode="review")`,PASS 才算完成

复用纪律(对话级绑定):
- 同一 CC 对话内 `advisor_create_task` 默认复用当前 kimi 会话(改名即可,上下文延续);
  只有明确要新开顾问会话时才 `force_new=True`。
- `advisor_consult` 是异步的:立即返回任务号 #t<n>,**必须接着 `advisor_poll('t<n>')` 取回结果**,
  不要等 consult 本身返回长文;轮询间隔随意(poll 免确认)。顾问完成前可先干别的活。
- `advisor_consult` 默认走当前对话绑定,直接发消息即可,不需要 task_id。
- 多会话/双窗口场景才用 `task_id` 显式指定(先 `advisor_list_tasks` 查会话名)。
- 对话收尾用 `advisor_close_task`(默认当前对话),下次 create 自然新开。

成本纪律:
- 简单问题直接做,别调顾问工具。
- 用户说"请顾问 / 用 advisor / /advisor / /blueprint / /review"时,必须调用,别自作主张简化。
