# 宠物资源包格式 v1

运行包只包含数据与本地素材，不是额外 Python 插件。完整参考为 `desktop_pet/packs.py` 与 `desktop_pet/pets/`；加载器限制比本文优先。

## 最小包

```text
my-spirit/
  pet.json
  assets/idle.svg
  LICENSE
```

```json
{
  "schema_version": 1,
  "id": "my-spirit",
  "name": "我的精灵",
  "version": "1.0.0",
  "author": "作者",
  "license": "CC0-1.0",
  "canvas": [188, 188],
  "animations": {
    "idle": {
      "frames": ["assets/idle.svg"],
      "fps": 8,
      "loop": true,
      "motion": "breathe"
    }
  },
  "reactions": {
    "pet.poke": {
      "animation": "idle",
      "text": "我在呢！",
      "priority": 20,
      "duration": 2,
      "cooldown": 3
    }
  },
  "metric_rules": []
}
```

许可证示例仅表示字段写法，不授予用户素材任何权利；填写实际授权。

## 基础字段

`schema_version` 当前只能为整数 `1`。`id`、`name`、`version`、`author`、`license` 为必填非空字符串，至多 256 字符。`id` 为小写字母开头，后接小写字母、数字、`_` 或 `-`，总长不超过 64。可选 `description` 至多 2000 字符。

`canvas` 为 `[宽,高]`，每边 32..2048，默认 `[188,188]`。SVG 建议使用同尺寸 `viewBox`；所有动画保持一致画布、主体比例和落脚点。

## 动画

`animations` 必须包含 `idle`，最多 64 个动作，每个动作至少一帧，只接受 `.svg` 与 `.png`。帧路径相对包根目录，使用 `/`，不能为绝对路径、父级路径或链接。

| 字段 | 含义 |
|---|---|
| `frames` | 非空帧路径列表，每动作最多 256 帧 |
| `fps` | 0.1..60，默认 8 |
| `loop` | 是否循环，默认 true |
| `motion` | 仅 `none/breathe/bounce/shake`，默认 breathe |
| `sprite` | 可选 PNG 精灵图参数，仅允许一个 PNG 文件 |

精灵图示例：

```json
{
  "frames": ["assets/walk.png"],
  "fps": 10,
  "loop": true,
  "motion": "none",
  "sprite": {"frame_width": 188, "frame_height": 188, "count": 8, "columns": 4}
}
```

帧按行排列，范围不得超出原图。SVG 使用 Qt 可渲染的形状、路径、文本、渐变与裁剪；不支持脚本、外部图片、外部字体、CSS/SMIL 动画或任意自定义图层脚本。

## 事件与反应

`reactions` 将事件名映射到动作，动作名必须存在。`text` 为可选短句，最长 500 字符；`priority` 为 0..1000，越大越优先；`duration` 为秒，0..60；`cooldown` 为秒，0..3600。未配置的事件直接忽略。

宿主事件包括 `game.ready/playing/joking/win/lose/study/probability/replay/replay_probability`，鼠标包括 `pointer.move/left/left_release/right/right_release/chord/chord_release/preflag`。`game.finished` 为结算信息，不代表胜利，不要在它与 `game.win` 上重复庆祝；运行器单独显示该事件的结算文字。详细编码、阶段和指标见 [HOST_CAPABILITIES.md](HOST_CAPABILITIES.md)。

桌宠自身事件名称以当前运行器和内置包为准，例如 `pet.poke`。自定义指标事件可以自由命名，再在 `reactions` 里配置其动作。

## 指标规则

```json
{
  "metric_rules": [
    {"metric": "game_time", "operator": ">=", "threshold": 60, "phase": "live", "event": "milestone.minute"}
  ],
  "reactions": {
    "milestone.minute": {
      "animation": "idle",
      "text": "稳住，慢慢来。",
      "priority": 10,
      "duration": 2,
      "cooldown": 30
    }
  }
}
```

`operator` 支持 `>=`（默认）、`>`、`<=`、`<`；`phase` 默认 `live`，也可为 `finished`、`replay` 或 `any`。每条规则每局最多触发一次；初次观测已经满足条件也可触发，不要求先看到阈值另一侧的数据。缺失或无效数值跳过。`metric_rules` 中的 `cooldown` 不生效，冷却由对应 `reactions` 动作控制。持续条件、组合条件、表达式和任意代码不属于首版规范。

不要把实时占位零当作真实完成度。当前正常实战可用指标不等于结算指标；先核对能力表再配置。不会通过读取棋盘或开启作弊补齐指标。

## 安全预算

最多 256 文件、32 MiB 总量；单图最多 4 MiB、尺寸不超过 4096，每包动作累计最多 2048 帧。SVG 禁止 DTD/实体、脚本和外部引用，并限制节点及属性复杂度。包内禁止执行文件。导入拒绝路径穿越和链接，不覆盖同 ID 已安装包。

## 校验、预览、打包

使用具有 PySide6 的 Python，从插件仓库运行：

```powershell
python tools/pet_pack.py validate path/to/my-spirit
python tools/preview_pet.py path/to/my-spirit --animation idle --output outputs/idle.png
python tools/pet_pack.py pack path/to/my-spirit --output outputs/my-spirit.zip
```

预览支持 `--frame` 和 `--size`，只输出静态帧，不证明动作时序或宿主联动已通过。输出路径放在宠物目录外，防止预览与 ZIP 混入资源包。
