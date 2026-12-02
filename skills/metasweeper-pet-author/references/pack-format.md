# 宠物包 v1 格式快照

对应通用运行器 2026-12-02 实现。此文件随 Skill 独立分发，制作时无需先找到原仓库；有新版加载器时以其校验结果为准。

## 文件与身份

包根有 `pet.json`，素材通常放 `assets/`，另附说明与许可证。复制 Skill 的 `assets/starter-pet/` 可得到完整最小模板。`schema_version` 为整数 `1`。必填非空字符串 `id/name/version/author/license` 最长 256 字符。ID 为小写字母开头，后接小写字母、数字、`_`、`-`，总长不超过 64。`description` 可选，最多 2000 字符。

`canvas` 默认 `[188,188]`，每边 32..2048。图片路径相对包根，使用 `/`，禁止绝对路径、父级路径、链接。

## 动画

`animations` 必须包含 `idle`，最多 64 动作。格式：

```json
{
  "idle": {
    "frames": ["assets/idle.svg"],
    "fps": 8,
    "loop": true,
    "motion": "breathe"
  }
}
```

只接受 SVG/PNG，每动作 1..256 帧，`fps` 为 0.1..60，`loop` 默认 true。`motion` 仅可用 `none/breathe/bounce/shake`，默认 breathe。`motion` 是运行器的整体动作预设，不是任意 SVG 分层关键帧。

PNG 精灵图只填一个 `frames` 路径，加 `sprite`：

```json
{"frame_width":188,"frame_height":188,"count":8,"columns":4}
```

帧按行排列，不能超出原图。所有素材画布和主体锚点保持稳定。SVG 使用基本形状、路径、文本、渐变和裁剪，不使用脚本、动画元素、外部字体或外部图片；文本字体可用性因平台而异，关键字形宜转路径。

## 触发反应

`reactions` 为事件名到动作的字典：

```json
{
  "pet.poke": {
    "animation":"idle", "text":"我在这里。",
    "priority":20, "duration":2, "cooldown":3
  }
}
```

动作名必须存在；台词最多 500 字符；优先级 0..1000，高值优先；持续 0..60 秒；冷却 0..3600 秒。没配置的事件忽略。内置事件例：`pet.loaded/poke/drag/sleep`；游戏事件见 [宿主能力](host-capabilities.md)。

`game.finished` 提供结算，运行器单独显示结算文字，不要用其重复播放 `game.win/lose` 庆祝动作。自定义指标事件可自由命名，在 `reactions` 中接入。

## 指标规则

```json
{
  "metric_rules": [
    {"metric":"game_time","operator":">=","threshold":60,
     "phase":"live","event":"milestone.minute"}
  ]
}
```

`operator` 为 `>=`（默认）、`>`、`<=`、`<`；`phase` 为 `live`（默认）、`finished`、`replay`、`any`。每条规则每局最多一次；首次观测已达标也会触发。缺失值跳过。冷却只配置在 reaction；metric_rule 的 `cooldown` 不参与调度。无表达式、持续条件或组合条件。

## 安全预算与工具

最多 256 文件、32 MiB 总量；单图 4 MiB、最长边 4096；累计动作帧最多 2048。禁止执行内容、链接、路径穿越、SVG DTD/实体和外部引用。导入不覆盖同 ID 安装包。

从实际插件仓库使用具备 PySide6 的 Python：

```text
python tools/pet_pack.py validate path/to/pet
python tools/preview_pet.py path/to/pet --animation idle --frame 0 --output outputs/idle.png
python tools/pet_pack.py pack path/to/pet --output outputs/pet.zip
```

预览仅证明静态帧显示，输出必须在资源包外；不能替代动作时序或实际宿主联动验收。
