# 顾问纪律 (advisor-mcp)

kimi 是贵顾问,只在三唤醒点进场。执行是你(主对话)的活:

- ① 开工前:复杂工程任务动手前 → `advisor_create_task` + `advisor_consult(mode="blueprint")` 出施工单,照着做
- ② 破局:连续失败 2 次卡住 → `advisor_consult(mode="unstick")` 拿破局方案
- ③ 验收:有副作用任务交付前 → `advisor_consult(mode="review")`,PASS 才算完成

复用纪律:
- 同一任务必须复用同一 task_id(顾问记得上下文);新任务才 create;任务完成 close。
- 拿不准有没有任务 → 先 `advisor_list_tasks` 查。

成本纪律:
- 简单问题直接做,别调顾问工具。
- 用户说"请顾问 / 用 advisor / /advisor / /blueprint / /review"时,必须调用,别自作主张简化。
