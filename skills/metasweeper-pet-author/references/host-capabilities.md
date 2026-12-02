# 宿主能力快照

核对于 2026-12-02，来自元扫雷官方 `shared_types/queries.py`、`shared_types/events.py`、`app/plugin_queries.py`、`config/constants.py`、`mineSweeperGUIEvent.py`。独立安装 Skill 可查此表；新宿主版本应重新核对协议。

## 事件名

- 状态：`game.ready/playing/joking/win/lose/study/probability/replay/replay_probability`。
- 结算：`game.finished`，不等于胜利或失败，也可能是中断、重开或离开正式状态；运行器处理其结算文字，宠物胜负动作仅接 `game.win/lose`。
- 鼠标：`pointer.move/left/left_release/right/right_release/chord/chord_release/preflag`。位置是棋盘行列，不是桌面坐标，不保证右键就成功插旗。
- 生命周期：`round.reset` 用于重置每局触发与冷却；`host.disconnected` 表示断线，应清空过期指标。

当前宿主鼠标事件发送不检查 `allowed_controls`；插件默认可订阅，但不能借此访问隐藏地雷或绕过其他权限。插件不订阅 `BoardUpdateEvent`、不调用 `GetBoardStateQuery`、不申请作弊控制权限。

## 指标分阶段

| 阶段 | 可用信息 |
|---|---|
| live | `game_time` 秒、`mines_remaining`、`rows`、`cols`、`mines`、`level`、`mode`、`bbbv` 总量 |
| live 观测 | `observed_left_presses`、`observed_right_presses`、`observed_chords`，只统计插件实际收到的操作，不是宿主完整有效操作指标 |
| finished | `rtime` 秒、`left/right/double/cl/ce/rce/lce/dce`、`bbbv_solved/zini/flag/path/op/isl/pluck` |
| finished 派生 | `bbbvs = bbbv_solved/rtime`、`click_rate = cl/rtime`、`efficiency = ce/cl`、`progress = bbbv_solved/bbbv` |
| replay | parsed-video 查询可提供 `rtime/bbbv_solved/progress`，不默认触发实战目标 |

正常实时 BaseVideo 查询的 `rtime/bbbv_solved` 是占位零，`progress` 为 None，不能当真实数据使用。当前接口不能提供正常实战连续实时 3BV/s、正式有效点击率、完整鼠标路径或真实完成度。

缺失、NaN、Inf 统一不可用，显示“—”；分母零时派生值为 None。`is_official/is_fair` 只显示宿主返回，不自行授予正式公平资格。不能通过内存读取、运行时注入或开启棋盘作弊补齐缺失指标。

## 原始编码陷阱

资源作者通常只用统一事件名。修改运行器时才需处理两套编码：

- `GameStatusChangeEvent` / 查询 `game_status_code`：1 ready、2 playing/joking、3 win/jowin、4 fail/jofail、5 show、6 study、7 display、8 showdisplay。需查询字符串或结算区分正式与非正式。
- `GameFinishedEvent.game_state`：0 ready、1 study、2 show、3 playing、4 joking、5 fail、6 win、7 jofail、8 jowin、9 display、10 showdisplay。

不能把 `GameBoardState` 直接用于解析状态推送。实时只读查询不重叠、超时退避，动画帧率不能直接等于查询频率。
