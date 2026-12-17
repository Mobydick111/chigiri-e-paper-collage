# Chigiri-e · 相册撕纸拼贴

把旅行照片、日常随拍变成一幅撕纸画。每一片纸都从你提供的照片取材。除了成品 PNG，你还会得到一个可在浏览器里打开的互动网页，点击纸片可以看到它来自哪张照片、裁取了哪个位置。

![用照片里的青色纹理拼成的飞鱼](skills/chigiri-e-paper-collage/references/knowledge/evidence/sha256/57046b4c63be04c40efdac55877e2197273d0abac7d37fd55916d94882b45da2.png)

## 安装到 Codex

先准备 Python 3.12 和 Node.js 22.20 或更新版本。下面的命令适用于 macOS 和 Linux。Windows 用户请在 WSL 中运行 Codex 和安装命令。

**第一步，安装 Skill。** 使用 [Skills CLI](https://github.com/vercel-labs/skills) 安装到当前用户。

```sh
npx skills add Mobydick111/chigiri-e-paper-collage --skill chigiri-e-paper-collage -g -a codex
```

如果已经下载仓库，可以在仓库根目录把上面的 `Mobydick111/chigiri-e-paper-collage` 换成 `.`。也可以手动把 [Skill 目录](skills/chigiri-e-paper-collage) 完整复制到 `~/.agents/skills/` 下。安装前请检查是否已有同名 Skill，尤其是指向开发目录的本地链接。

**第二步，安装图像处理依赖。** 在终端执行一次。环境放在 Skill 外，更新 Skill 后可以继续用。

```sh
skill="$HOME/.agents/skills/chigiri-e-paper-collage"
python3.12 -m venv "$HOME/.venvs/chigiri-e-paper-collage"
. "$HOME/.venvs/chigiri-e-paper-collage/bin/activate"
python -m pip install -r "$skill/requirements.txt"
python "$skill/scripts/check_environment.py"
```

重新打开 Codex 会话，确认能看到 `$chigiri-e-paper-collage`。本地自检只检查 Python 依赖和知识库。创作需要智能体能读取图片并使用生图、编辑工具。默认优先使用内置工具，缺少相应能力时可[配置自己的 OpenAI API](skills/chigiri-e-paper-collage/references/image-backends.md)。API 调用可能产生费用。

正式拼贴还需要能够独立看图的子 Agent。锁定素材前，它会对照参考图、照片和真实试贴检查色彩、纹样与细节。退回后主 Agent 最多返修两轮，每轮重新送审。无法调用独立评审时会保留试贴，等恢复后继续。

## 第一次创作

把 JPG、PNG 或 WebP 照片放在一个文件夹里，在 Codex 中发送下面任意一条。把示例路径改为自己的照片路径。

| 想做什么 | 可以这样说 |
| --- | --- |
| 让它看相册选题 | `$chigiri-e-paper-collage album "./旅行照片" 选一个小场景做拼贴。` |
| 已经想好主体 | `$chigiri-e-paper-collage text 一盏鲤鱼灯，用 "./旅行照片" 做拼贴。` |
| 参考图片构图 | `$chigiri-e-paper-collage ref "./猫.jpg" 照着猫的姿态画，从 "./旅行照片" 选材。` |
| 沿用现成画稿 | `$chigiri-e-paper-collage direct "./定稿.png" 保留纸缝，用 "./旅行照片" 换材质。` |

[更多用法和画稿要求](examples/README.md) · [七阶段拼贴速查](skills/chigiri-e-paper-collage/references/knowledge/quick-reference.md)

## 照片与隐私

智能体会读取照片。根据所选服务和任务，画稿、参考图或局部素材可能发送给图像服务。请只使用有权处理的素材。**互动网页内含可回看的照片**，分享前先检查每张来源图。只想展示成品时，可以单独分享 PNG。

把相册、制作目录、API 密钥和个人经验记录留在仓库外。不要把包含个人路径、原照或密钥的日志贴到公开问题中。

## 常见问题

- **找不到 Skill？** 确认安装目录下直接有 `SKILL.md`，重启会话。其他智能体的安装位置可能不同。
- **缺少 Python 包？** 在同一个虚拟环境里重新执行第二步。升级后也应重新核对依赖，图像库版本变化可能影响像素。
- **生图失败？** 检查当前工具是否支持图像编辑。使用自有 API 时，请确认账号有指定模型的使用权限，密钥保存在仓库外。
- **怎样打开结果？** 在浏览器中打开交付的 HTML。网页检查工具需要 Node.js 和 Chrome 或 Chromium，查看成品无需安装开发工具。

## 开发与授权

欢迎提交问题和改进。[参与贡献](CONTRIBUTING.md) · [开发与验证](docs/README.md)

原创代码、文档和项目自有素材采用 [MIT](LICENSE)。用户提供的照片及外部作品遵循各自权利人的授权。木村セツ作品的[观察笔记](skills/chigiri-e-paper-collage/references/kimura-observation.md)提供来源链接。

- [Paperlab 0.9.1](https://www.npmjs.com/package/paperlab/v/0.9.1) 的 `sticker` 和 `lift` 动效由 Noor Mtir 创作，Copyright 2026 Noor Mtir，采用 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0)。已提取这两个组件，与 Three.js 0.185.1 和 Zod 4.6.7 一起压缩打包。后两者采用 MIT。[完整许可证和署名](skills/chigiri-e-paper-collage/assets/source-return/vendor/NOTICES.txt)也随互动网页分发。
- [Child Fun Sans、Tape Flow 和 ZCOOL KuaiLe](skills/chigiri-e-paper-collage/assets/source-return/fonts) 各自遵循 SIL Open Font License 1.1。
- 归位图标使用 [Font Awesome Free 6.7.2](https://fontawesome.com/license/free) 的 arrow-rotate-left，© Fonticons, Inc.，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，以 Canvas 路径绘制并添加网点效果。
