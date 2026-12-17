# 开发与验证

用户安装请看[首页](../README.md)。运行文件都在 [skills/chigiri-e-paper-collage](../skills/chigiri-e-paper-collage)。从仓库根目录执行以下命令，所有测试使用合成素材或脱敏样本，无需真实 API 密钥。

```sh
skill=skills/chigiri-e-paper-collage
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r "$skill/requirements.txt"
python "$skill/scripts/check_environment.py"
python -m unittest discover -s tests
```

浏览器测试使用 Node.js 24 和 Chrome 或 Chromium。脚本会在 macOS 应用目录和 PATH 中查找，必要时把可执行文件的绝对路径设为环境变量 `CHROME`。缺少工具时本机浏览器测试会跳过。CI 在 macOS 和 Ubuntu 上运行，要求有 Chrome。原生 Windows 暂未验证，请在 WSL 使用 Linux 环境。

## 测试安装结果

已提交修改后，可以从 HEAD 导出到本地临时目录，核对真正会安装的文件。平时直接在仓库开发，用户可以从仓库安装，无须下载这个导出目录。

```sh
python tools/export_skill.py
SKILL_UNDER_TEST="$PWD/dist/chigiri-e-paper-collage" python -m unittest discover -s tests -p test_distribution.py
SKILL_UNDER_TEST="$PWD/dist/chigiri-e-paper-collage" python -m unittest discover -s tests -p test_trial_review.py
```

试拼评审测试用合成图和模拟评语核对退回、局部换料、复审、锁定和预算。手工验收时，用独立子 Agent 对实际试贴执行[艺术评审](../skills/chigiri-e-paper-collage/references/materials.md#independent-trial-art-review)，核对其看图记录、评语和选材状态。保留相册和评审记录在本地。

升级动效依赖时，从官方发布包检查许可原文、版本和署名。复核打包文件头和生成的 HTML，确认单独分享后仍保留声明。将发布测试的摘要与已核对的声明保持一致。

## 复现与基准

[复现环境和诊断裁片](validation.md) · [性能测试](../benchmarks/README.md) · [四种请求示例](../examples/README.md)

以下命令只输出十种底纸的生成参数，不调用生图服务。

```sh
mkdir -p tmp
python tools/generate_paper_backgrounds.py --output tmp/backgrounds.json
```
