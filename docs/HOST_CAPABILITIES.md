# 宿主事件与指标能力表

核对来源：元扫雷源码 `shared_types/queries.py`、`shared_types/events.py`、
`app/plugin_queries.py`、`config/constants.py`、`mineSweeperGUIEvent.py`，2026-12-02。
本插件不订阅 `BoardUpdateEvent`、不查询 `GetBoardStateQuery`、不申请控制权限。

## 无作弊依赖的接口

| 来源 | 可取得内容 | 限制 |
|---|---|---|
| `GetGameStatusQuery` | 游戏状态、计时、剩余雷数、行列、总雷数、难度、模式 | 查询而非指标推送；不含点击效率等统计 |
| `GetGameContextQuery` | 上述内容、3BV 总量、公平/正式标记、模式上下文 | `bbbv_solved`、`rtime` 对实时 BaseVideo 是占位 0；实时 `progress` 为 None，不能当作真实进度 |
| `ButtonClickEvent` | 棋盘行列、鼠标操作类型、操作前后按键状态 | `_send_button_event` 无 allowed_controls 检查；并非桌面绝对坐标，也不能由此断言成功插旗 |
| `GameStatusChangeEvent` | 前后状态编码 | 使用 GAME_EVENT_STATE_MAP，而不是 GameBoardState 的 0..10 编码 |
| `GameFinishedEvent` | 用时、左右双击、总操作、有效操作、3BV、已完成 3BV、Zini、旗数、路径、OP、ISL、Pluck、公平/正式标记 | 使用 GAME_STATE_ORDER 的 0..10 编码；离开 playing 以及部分 joking/show 状态也可发送，不一定是胜负 |

实时以低频只读查询（建议 2 Hz，超时退避，禁止重叠查询）接入。
动画刷新与查询频率分离。宿主不可用时清空指标并恢复普通桌宠，不能保留过期数值。

## 两套状态编码

| 状态推送 / 查询 `game_status_code` | 含义 |
|---|---|
| 1 | ready |
| 2 | playing 或 joking，需查询状态字符串才能区分 |
| 3 | win 或 jowin，需状态字符串/结算区分 |
| 4 | fail 或 jofail，需状态字符串/结算区分 |
| 5 | show |
| 6 | study |
| 7 | display |
| 8 | showdisplay |

`GameFinishedEvent.game_state`：0 ready、1 study、2 show、3 playing、4 joking、
5 fail、6 win、7 jofail、8 jowin、9 display、10 showdisplay。
`shared_types/enums.py` 的 GameBoardState 不能直接用于解析状态推送。

## 统一指标命名

- 实时：`game_time`（秒）、`mines_remaining`、`rows`、`cols`、`mines`、`level`、`mode`、`bbbv`（宿主实际提供的总量）。
- 观测操作计数：`observed_left_presses`、`observed_right_presses`、`observed_chords`。仅统计插件收到的当前实战输入，不是宿主正式有效点击指标，订阅之前的操作无法补齐。
- 结算：保留宿主字段 `rtime`、`left`、`right`、`double`、`cl`、`ce`、`rce`、`lce`、`dce`、`bbbv_solved`、`zini`、`flag`、`path`、`op`、`isl`、`pluck`。
- 派生结算：`bbbvs = bbbv_solved / rtime`、`click_rate = cl / rtime`、`efficiency = ce / cl`、`progress = bbbv_solved / bbbv`。分母为零或缺失时为 None。
- 录像：宿主 parsed-video 查询可提供 `rtime`、`bbbv_solved`、`progress`，标记 `phase=replay`，不触发默认实战指标目标。
- 缺失、NaN、Inf：统一 None，界面应显示 “—”；不得自动转换成 0。
- `is_official`、`is_fair`：只显示宿主返回值，不自行授予正式/公平资格。

## 适配器接口

`TelemetryAdapter` 不依赖宿主、Qt 或棋盘；应仅由插件工作线程调用。

- `status(current, last=None)`：接受实际推送数字、状态字符串或带 current_status 的事件对象，返回 `list[PetEvent]`。
- `mouse(event)`：接受带 button/row/col/old_state/new_state 的对象。
- `context(result)`：接受成功查询对象；None 或 success=False 视作不可用。
- `finished(event)`：接受结算对象；单独解析结算编码。
- `thresholds(rules)`：按 `{id?, metric, threshold, event, operator?:">=", phase?:"live"}` 触发，每局一次，默认仅实战；支持 `>`、`>=`、`<`、`<=`。
- `disconnect()`：清空实时与结算缓存；已连接状态断开时发一次 `host.disconnected`。
- `metrics`：当前指标字典；每条 `PetEvent(name, metrics, text="")` 保存独立快照。

新一局或进入录像时先发 `round.reset`，运行器应清理本局规则与冷却。
状态事件：`game.ready`、`game.playing`、`game.joking`、`game.win`、`game.lose`、
`game.study`、`game.probability`、`game.replay`、`game.replay_probability`。
结算另发 `game.finished`，和 win/lose 分开，资源包应只在 win/lose 上庆祝/安慰，
finished 用于成绩卡，避免重复动作。鼠标：`pointer.move`、`pointer.left`、
`pointer.left_release`、`pointer.right`、`pointer.right_release`、`pointer.chord`、
`pointer.chord_release`、`pointer.preflag`。这些名称不声称对应成功揭开或成功标旗。

## 明确不支持的承诺

当前官方查询不能在正常实战中提供连续实时 3BV/s、正式有效点击率、完整鼠标路径或真实完成度。
不能访问宿主内部 Python 对象、注入或读取进程来补齐，也不能要求用户开启棋盘/控制作弊开关。
新接口出现后先核实协议与权限，再扩展能力表和适配器。
