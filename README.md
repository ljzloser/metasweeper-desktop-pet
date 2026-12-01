# Meta-Minesweeper Desktop Pet

元扫雷第三方插件：一只住在桌面上的黄土狗（Cheems）。它只读取元扫雷的官方插件事件，不读取游戏内存、不注入进程、不模拟输入。

## 功能

- 无边框、透明、置顶的桌宠窗口，不占任务栏，不抢游戏焦点。
- 拖动换位置，位置写入插件数据目录，重启后恢复。
- 右键菜单：打个招呼、暂停/继续动画、重置位置、隐藏桌宠。
- 待机、游戏中、胜利、失败、睡觉五种状态；被戳时会弹一下并说话。
- 可选对话气泡、鼠标穿透、总在最前、大小、透明度、帧率。
- 长时间没有游戏事件会自己睡觉；鼠标操作或游戏事件会叫醒它。

桌宠形象来自网络 Cheems 表情包：[PNGWing 素材来源](https://w7.pngwing.com/pngs/132/187/png-transparent-cheems-dog.png)。素材授权尚未核实，代码的 GPLv3 许可证不代表该图片获得同样授权；公开再分发前请自行确认相关权利。

## 安装

在插件管理器的插件市场搜索 `metasweeper-desktop-pet`，安装后重启插件管理器。也可以把 `desktop_pet/` 目录复制到元扫雷的 `plugins/` 或 `user_plugins/` 目录。

插件稳定标识为 `desktop_pet`，数据保存在 `data/plugin_data/DesktopPetPlugin/`，窗口位置在其中的 `state.json`。

## 使用

1. 在插件管理器中启用「桌宠」。
2. 桌宠默认出现在主屏右下角；拖动即可换位置。
3. 右键桌宠打开菜单；插件标签页里也有显示、隐藏、重置位置和打招呼按钮。
4. 大小、透明度、鼠标穿透、帧率、入睡时间在插件设置页调整。

鼠标穿透开启后，鼠标会直接穿过桌宠，此时无法拖动或右键；回到插件设置页关闭即可。

## 游戏事件

| 事件 | 桌宠表现 |
|---|---|
| 准备 / 研究 | 待机、呼吸、眨眼 |
| 游戏中 / 作弊中 | 专注表情、轻微晃动 |
| 胜利 | 跳起来、星星、对话气泡显示用时 |
| 失败 | 摇头、沮丧表情、安慰气泡 |
| 播放录像 | 待机 |
| 长时间无事件 | 睡觉、Zzz |

只订阅 `GameStatusChangeEvent` 和 `GameFinishedEvent`。不订阅鼠标移动，不读取棋盘内容，也不发送任何控制指令。

## 开发与测试

在已按主仓说明安装开发依赖的环境中，设置元扫雷源码路径，再从本仓库根目录运行测试：

```powershell
$env:PYTHONPATH = 'D:\work\Python\Solvable-Minesweeper\src'
$env:QT_QPA_PLATFORM = 'offscreen'
& 'D:\work\Python\Solvable-Minesweeper\.venv\Scripts\python.exe' -m pytest
```

插件运行依赖由宿主提供，`desktop_pet/requirements.txt` 不新增第三方包。

修改插件后，可把包目录同步到本机宿主：

```powershell
.\tools\sync_to_host.ps1
```

默认目标是 `D:\work\Python\Solvable-Minesweeper\user_plugins\desktop_pet`；目标必须位于宿主 `user_plugins` 目录内。

## 兼容性

- 宿主：元扫雷 3.3.4 及以上，PySide6 6.12+。
- 平台：Windows 优先；其他平台使用 Qt 的透明窗口能力，未做专门测试。
- 桌宠使用随插件附带的透明 PNG，由 Qt 加载，动画与装饰由 `QPainter` 绘制；运行时不依赖 Pillow。

[GPLv3 许可证](LICENSE)
