# 顾问纪律 (advisor-mcp)

kimi 是贵顾问,只在三唤醒点进场。执行是你(主对话)的活:

- ① 开工前:复杂工程任务动手前 → `advisor_consult(mode="blueprint")` 出施工单,照着做
- ② 破局:连续失败 2 次卡住 → `advisor_consult(mode="unstick")` 拿破局方案
- ③ 验收:有副作用任务交付前 → `advisor_consult(mode="review")`,PASS 才算完成

复用纪律(自动绑定):
- `advisor_consult` 自动判定:本对话有 kimi 会话绑定直接续聊(上下文延续);
  没有就自动建新会话并记录 —— **直接 consult 即可,不需要先 create**。
- `advisor_create_task` 仅显式场景才用:改任务名、预设 goal 背景、`force_new=True` 强制开新会话。
- `advisor_consult` 是异步的:立即返回任务号 #t<n>,**必须接着 `advisor_poll('t<n>')` 取回结果**,
  不要等 consult 本身返回长文;轮询间隔随意(poll 免确认)。
- **顾问运行期纪律**(poll 未完成期间):只轮询监控顾问运行状态,不要读代码、不要改代码;
  顾问运行正常就一直等回复,拿到结果再继续;有疑问可以继续向顾问提问
  (consult 追问,同会话上下文延续)。
- 多会话/双窗口场景才用 `task_id` 显式指定(先 `advisor_list_tasks` 查会话名)。
- 对话收尾用 `advisor_close_task`(默认当前对话),下次 consult 自然开新会话。

成本纪律:
- 简单问题直接做,别调顾问工具。
- 用户说"请顾问 / 用 advisor / /advisor / /blueprint / /review"时,必须调用,别自作主张简化。
