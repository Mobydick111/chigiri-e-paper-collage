<div align="center">

**中文** · [English](./README.md)

# Chigiri-e Paper Collage · 相册撕纸拼贴

</div>

**把你喜欢的照片打碎、重组，拼成一幅受[木村セツ](https://x.com/setsu0107)启发的撕纸画。**

给 Chigiri-e 一组照片，它会从中挑选颜色、纹理和图案，一片片拼出新的画面。你会得到一张高清 PNG 和一个互动网页。打开网页，点选任意一片纸，就能找到它在原照中的位置，单独调整取景、颜色和纸边。

[![MIT](https://img.shields.io/badge/License-MIT-597459)](LICENSE)
![Codex](https://img.shields.io/badge/Codex-222222)
![Claude Code](https://img.shields.io/badge/Claude_Code-B95B3C)
[![最新版本](https://img.shields.io/github/v/release/Mobydick111/chigiri-e-paper-collage?label=version)](https://github.com/Mobydick111/chigiri-e-paper-collage/releases/latest)

[作品画廊](#作品画廊) · [在线体验](#在线体验) · [逐片编辑](#逐片编辑) · [快速安装](#快速安装) · [试试看](#试试看)

<img src="demo.webp" width="100%" alt="撕纸拼贴互动演示">

## 作品画廊

<table width="100%">
  <tr>
    <td width="50%" align="center"><img src="gallery/把东极岛装进瓶里.webp" alt="瓶中的灯塔" width="100%"><br><strong>瓶中的灯塔</strong></td>
    <td width="50%" align="center"><img src="gallery/泉州游鱼.webp" alt="鲷鱼" width="100%"><br><strong>鲷鱼</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="gallery/舌尖一卷.webp" alt="舔嘴的橘猫" width="100%"><br><strong>舔嘴的橘猫</strong></td>
    <td width="50%" align="center"><img src="gallery/风中的猎隼.webp" alt="枝头的猎隼" width="100%"><br><strong>枝头的猎隼</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="gallery/镜里的格拉纳达.webp" alt="手镜里的宫殿" width="100%"><br><strong>手镜里的宫殿</strong></td>
    <td width="50%" align="center"><img src="gallery/盆沿上的一抹蓝.webp" alt="木盆里的蓝染布" width="100%"><br><strong>木盆里的蓝染布</strong></td>
  </tr>
</table>

## 在线体验

**[在线体验《泉州潮生》 ↗](https://mobydick111.github.io/chigiri-e-paper-collage/)**

用手机或电脑浏览器打开作品，无需安装。点「归位」，看纸片飞回各自的照片，再点「拼回」，看它们重新组成画面。试着选中一片纸，换个取景。

## 灵感来源

我很喜欢 [木村セツ](https://x.com/setsu0107) 的撕纸拼贴作品。她以废旧报纸为素材，而受到她的启发，我也想用自己喜欢的照片来做拼贴，把旅行中的见闻、日常的片段和珍贵的回忆打散、重组，让那些曾经的经历以另一种样子呈现出来。

## 它能做什么

| 环节 | Chigiri-e 可以做什么 |
| --- | --- |
| 选题 | 浏览一组照片，构思两个场景，从中选一个来画。也可以由你指定主体。 |
| 构图 | 根据文字或参考图创作画稿，也可以沿用你已有的拼贴定稿。 |
| 选材 | 从照片中寻找合适的文字、图案、色彩和光影，逐片取景、试贴。 |
| 拼贴 | 模拟纸张撕开后露出的纤维、毛边和白色纸芯，以及纸片叠放时的投影。 |
| 互动 | 让纸片归位、重新拼合，查看每片纸的来源并单独编辑。 |
| 印刷与落款 | 为整幅画添加 CMYK 印刷网点，也可以请智能体制作个人印章，添上手写日期。 |
| 输出 | 导出高清 PNG 和可独立打开的互动 HTML。 |

## 拼贴美学与创作规则

### 从照片里找合适的「纸」

相册里没有鱼，也能拼出一条飞鱼。画稿决定鱼鳞和鱼鳍的形状，照片提供每一片纸上的细节。

![《泉州潮生》中的飞鱼展开浅蓝色长鳍，青绿色鳞片从橙红色尾鳍一路延伸到鱼头](泉州潮生.webp)

*《泉州潮生》。顺着鱼身看，一片片青绿色的鱼鳞里，圆润的釉纹和细长的海藻纹理交错出现。*

| 照片里的素材 | 可以拼成 | 取景时看什么 |
| --- | --- | --- |
| 青釉和海藻 | 飞鱼的鳞片 | 交替使用圆润的釉纹和细长的线条，让相邻的鳞片彼此分明。 |
| 有薄云的天空 | 展开的鱼鳍 | 保留大块浅蓝色，把云层的明暗变化留在长纸片里。 |
| 水面反光 | 银色的鱼背 | 让一条亮纹顺着鱼背延伸，旁边留一点暗色。 |
| 金色装饰纹样 | 手镜的金属边框 | 找到亮线紧邻暗带的地方，沿着镜框的弧度安排纹样。 |

### 决定撕多大，贴多密

鱼鳞适合用小纸片错落排列，鱼鳍则用几张长纸片舒展开来。遇到一片本身就有明暗变化的素材，尽量把它留完整，让照片里的光影表现物体的起伏。

### 留住纸边和原色

相邻两片颜色接近时，可以让接缝露出一点底纸。纸片叠起来的地方，用毛边、白芯和浅浅的投影表现厚度。选材时优先找颜色接近的照片，再做小幅调整，保留原有的纹理和明暗层次。

## 逐片编辑

假如一片鱼鳞上的花纹横穿鱼身，你可以只改这一片。

1. **点选鱼鳞。** 打开「取样」，查看来源照片和取样框。
2. **调整取景。** 拖动取样框移动位置，拖四角缩放，在角点外侧拖动旋转。让花纹顺着鱼身走，鱼鳞的轮廓和位置保持不变。
3. **看它和旁边的鳞片是否协调。** 在「调色」里降低一点饱和度，或在「纸边」里调窄白边。
4. **导出 PNG。** 可以随时撤销、重做，也可以用「上一片」「下一片」接着调整。

| 调整范围 | 可调项目 |
| --- | --- |
| 单片取样 | 取样位置、缩放、旋转 |
| 单片调色 | 原作调色强度、亮度、对比度、饱和度、色相 |
| 单片纸边 | 撕边粗糙度、白边宽度 |
| 整幅画的 CMYK 网点 | 网线频率、网角偏移、输出 DPI、效果强度等 |

想换一张来源照片，或修改纸片形状，也可以让智能体从当前版本继续做。

> 只换左侧鱼鳍的素材，用相册里那张傍晚的天空。保留鱼鳍的轮廓，其他纸片都不动。

## 工作方式

```text
01  浏览照片    →  了解可用的颜色、纹理和图案
02  确定主题    →  自由选题，或沿用你指定的主体
03  准备画稿    →  根据文字或参考图创作，也可以直接使用定稿
04  描线分片    →  确定每片纸的轮廓和叠放顺序
05  取材试贴    →  在照片里逐片取景，放回整幅画中检查
06  撕纸合成    →  处理纸边、纤维、厚度和投影
07  审看修订    →  检查整体构图、主体特征和局部衔接
08  交付作品    →  高清 PNG + 互动 HTML
```

## 快速安装

支持 Codex 和 Claude Code。请准备 Python 3.12、Node.js 22.20 或更新版本。以下命令适用于 macOS 和 Linux，Windows 用户请在 WSL 中运行。自动检查互动网页还需 Chrome 或 Chromium。

### 1. 安装到你的智能体

**Codex**

```sh
npx skills add Mobydick111/chigiri-e-paper-collage --skill chigiri-e-paper-collage -g -a codex
```

**Claude Code**

```sh
npx skills add Mobydick111/chigiri-e-paper-collage --skill chigiri-e-paper-collage -g -a claude-code
```

### 2. 安装 Python 依赖并验证

将 `skill` 指向包含 `SKILL.md` 的安装目录。下面以 Codex 为例，Claude Code 用户可将第一行改为 `skill="$HOME/.claude/skills/chigiri-e-paper-collage"`。

```sh
skill="$HOME/.agents/skills/chigiri-e-paper-collage"
python3.12 -m venv "$HOME/.venvs/chigiri-e-paper-collage"
. "$HOME/.venvs/chigiri-e-paper-collage/bin/activate"
python -m pip install -r "$skill/requirements.txt"
python "$skill/scripts/check_environment.py"
```

重开会话，确认能找到 `$chigiri-e-paper-collage`（Codex）或 `/chigiri-e-paper-collage`（Claude Code）。

### 3. 确认图像能力

本地自检会检查 Python 依赖和知识库。完整创作还需要智能体能够看图、生成和编辑图片，并能调用独立的看图子智能体审看试贴。

- **Codex** 优先使用内置生图工具。
- **Claude Code 需要自行配置生图 API。**

如果没有可用的内置生图工具，你可以自行接入支持图片生成与编辑的 API 服务。

## 试试看

把照片放进同一个文件夹，选一句指令，把示例路径换成自己的。以下示例适用于 Codex，在 Claude Code 里将开头的 `$` 换成 `/` 即可。

### `album` · 让它看相册选题

```text
$chigiri-e-paper-collage album "./旅行照片" 从这组旅行照片里选一个有意思的小场景，拼成一张明信片。
```

### `text` · 用文字指定主体

```text
$chigiri-e-paper-collage text 一条跃出水面的飞鱼。用 "./旅行照片" 里的青釉纹样拼鱼鳞，用天空拼鱼鳍。
```

### `ref` · 参照一张图重新画

```text
$chigiri-e-paper-collage ref "./猫咪.jpg" 保留这只猫歪头的姿势和表情，用 "./旅行照片" 里的素材拼出它的花纹。
```

### `direct` · 沿用已有画稿

如果你想自己规划每片纸的形状和位置，或已经用其他模型生成了满意的拼贴画稿，可以用 `direct` 跳过重画。提供一张纸缝清晰、背景不透明、没有标注的定稿，Skill 会沿着已有的纸缝分片，再从你的相册中逐片选材，按原构图拼贴。

```text
$chigiri-e-paper-collage direct "./定稿.png" 沿现有纸缝分片，保留构图，用 "./旅行照片" 里的纹理重新拼贴。
```

## 输出与分享

| 文件 | 如何使用 |
| --- | --- |
| **高清 PNG** | 横版 1536 × 1024，竖版 1024 × 1536。适合保存、打印或分享成品。 |
| **互动 HTML** | 用手机或电脑浏览器打开。可以发送完整文件，也可以托管成网页，让朋友查看来源并动手调整。 |

**互动 HTML 内含可回看的来源照片。** 分享前请检查每张照片的完整画面，包括没有出现在拼贴里的部分。如果只想展示成品，分享 PNG 即可。

在网页里所做的调整保存在本机。要分享自己调整后的画面，请重新导出 PNG。

## 常见问题

<details>
<summary>可以用哪些 Coding Agent 运行？</summary>

- **Codex** 优先使用内置生图工具。调用指令为 `$chigiri-e-paper-collage`。
- **Claude Code 需要自行配置生图 API。** 调用指令为 `/chigiri-e-paper-collage`。

如果没有可用的内置生图工具，你可以自行接入支持图片生成与编辑的 API 服务。详见[快速安装](#快速安装)。

</details>

<details>
<summary>需要准备多少张照片？</summary>

建议准备 **5 张以上**的照片。可以选几张远景，再搭配布料、墙面、招牌或食物的特写。颜色和纹理越丰富，选材时就越有余地。

</details>

<details>
<summary>做一幅画需要多久？</summary>

通常需要 **15～30 分钟**。实际用时会随照片数量、画面复杂度、图像服务速度和修订次数而变化。

</details>

<details>
<summary>可以只修改一小块吗？</summary>

可以。调整原照取景、色彩或纸边时，直接在网页中点选那片纸。需要更换来源照片或重新分片时，告诉智能体要改的部位和希望保留的部分。

</details>

<details>
<summary>朋友需要安装 Skill 才能打开互动作品吗？</summary>

不需要。把完整的 HTML 文件发给朋友，用浏览器打开即可。如果聊天软件只显示文件预览，请先下载，再用浏览器打开。

</details>

## 项目结构

主要目录与文件如下。

```text
chigiri-e-paper-collage/
├── skills/
│   └── chigiri-e-paper-collage/
│       ├── SKILL.md                    # Skill 入口与创作指令
│       ├── requirements.txt            # Python 依赖
│       ├── agents/                     # 智能体配置
│       ├── assets/                     # 视觉与交互资源
│       │   ├── paper-backgrounds/      # 底纸素材
│       │   ├── paper-palette.json      # 纸张配色
│       │   ├── presets/                # 预设参数
│       │   └── source-return/          # 纸片归位动画与逐片编辑器
│       ├── references/                 # 创作方法与技术规范
│       │   ├── kimura-observation.md   # 木村セツ作品观察笔记
│       │   ├── subject-catalogue.md    # 选题参考
│       │   ├── geometry.md             # 纸片分区与几何规则
│       │   ├── materials.md            # 照片选材与取景
│       │   ├── assembly.md             # 撕纸与合成
│       │   ├── joint-review.md         # 成品审看与修订
│       │   └── knowledge/              # 创作经验知识库
│       └── scripts/                    # 图像处理与拼贴脚本
├── examples/                           # 使用示例
├── docs/                               # 开发与验证文档
├── benchmarks/                         # 性能基准测试
├── tests/                              # 自动化测试
├── tools/                              # 开发与导出工具
├── .github/workflows/                  # 持续集成
├── CONTRIBUTING.md                     # 贡献指南
├── README.md                           # 英文项目说明
├── README.zh.md                        # 中文项目说明
└── LICENSE                             # MIT 开源协议
```

## 参与贡献

欢迎在 [Issues](https://github.com/Mobydick111/chigiri-e-paper-collage/issues) 里反馈问题、分享作品和选材经验。比如，你用哪张照片里的什么纹理，拼出了怎样的效果？

提交 Pull Request 前请阅读[贡献指南](CONTRIBUTING.md)。公开分享请使用有权展示的作品，移除私人照片、本机路径、密钥和含原照的互动网页。

## 致谢与许可

感谢 [木村セツ](https://x.com/setsu0107) 带来的创作灵感。

项目原创代码、文档和自有素材采用 [MIT License](LICENSE)。使用本项目不会自动将你的照片和作品置于 MIT 协议下。第三方作品及素材的权利归各自权利人，使用和分享须遵守相应授权。

<details>
<summary>第三方组件、字体与图标</summary>

- [Paperlab 0.9.1](https://www.npmjs.com/package/paperlab/v/0.9.1) 的 `sticker` 和 `lift` 动效由 Noor Mtir 创作，© 2026 Noor Mtir，采用 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0)。项目提取了这两个组件，与 Three.js 0.185.1 和 Zod 4.6.7 一同压缩打包，后两者采用 MIT。[完整许可证和署名](skills/chigiri-e-paper-collage/assets/source-return/vendor/NOTICES.txt)随互动网页分发。
- [Child Fun Sans、Tape Flow 和 ZCOOL KuaiLe](skills/chigiri-e-paper-collage/assets/source-return/fonts) 遵循 SIL Open Font License 1.1。
- 归位图标改编自 [Font Awesome Free 6.7.2](https://fontawesome.com/license/free) 的 arrow-rotate-left，© Fonticons, Inc.，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，以 Canvas 路径重绘并添加网点效果。

</details>
