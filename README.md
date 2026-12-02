# MetaSweeper 通用桌宠

元扫雷第三方插件：通用桌宠运行器、可导入的宠物资源包，以及指导 AI 制作宠物的 Skill。默认角色为原创机甲电子宠物「雷灵」，不再将狗或任何角色写死到运行器中。

## 功能与边界

- SVG、透明 PNG、PNG 精灵图由 Qt 显示；资源包只包含配置和素材，不执行脚本。
- 透明置顶窗口、拖动、缩放、鼠标穿透、休眠及位置恢复。
- 游戏状态、鼠标操作与官方指标驱动陪玩动作；不读取棋盘、不开启作弊、不发送控制指令。
- 若安装了「历史记录」插件，点击桌宠会通过官方 `HistoryService` 查询最近同类战绩，说出胜率和预计 3BV；历史插件缺失或没有样本时给出明确回退。
- 实时与结算指标分开处理。宿主未提供的实时值显示不可用，不能以 `0` 冒充有效数据。
- 动作有优先级和冷却，指标达到阈值后每局触发一次，避免高频输入刷屏。
- 提供安静模式、减少动态效果和独立的游戏、鼠标、指标反应开关。

具体宿主能力与权限见 [能力表](docs/HOST_CAPABILITIES.md)；订阅事件不代表宿主一定推送。

## 安装与使用

在元扫雷插件市场搜索 `metasweeper-desktop-pet`，或将 `desktop_pet/` 复制到宿主 `user_plugins/`。启用后从插件页显示桌宠、切换角色、导入资源包和调整设置。

鼠标穿透启用后无法直接点击桌宠，可从插件页关闭。数据保存在宿主 `data/plugin_data/DesktopPetPlugin/`，升级不应清空用户设置。

## 制作自己的桌宠

- 包格式：[PET_PACK_FORMAT.md](docs/PET_PACK_FORMAT.md)。
- AI 制作 Skill：[SKILL.md](skills/metasweeper-pet-author/SKILL.md)。
- 实施范围：[DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md)。

宠物 ZIP 导入已安装的运行器；插件本身通过市场与版本 tag 升级。

仓库附带 Skill 可供 AI 直接读取。需要自动发现时，将整个 `skills/metasweeper-pet-author/` 复制到个人 Codex skills 目录，保留内部引用文件；调用工具时使用实际插件仓库路径。

## 开发

运行依赖由宿主提供，不新增 Pillow 或浏览器依赖。测试使用宿主环境：

```powershell
$env:PYTHONPATH = 'D:\work\Python\Solvable-Minesweeper\src'
$env:QT_QPA_PLATFORM = 'offscreen'
& 'D:\work\Python\Solvable-Minesweeper\.venv\Scripts\python.exe' -m pytest
```

修改后运行 `tools/sync_to_host.ps1` 同步宿主。该脚本限制目标必须位于预设宿主 `user_plugins` 内。

代码许可证见 [LICENSE](LICENSE)。宠物包分别声明素材来源和授权，代码许可证不代替第三方素材授权。
