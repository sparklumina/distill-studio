# 快速上手 — 5–10 分钟跑通第一次

[English](../QUICKSTART.md) | **简体中文** | [返回索引](README.md)

给第一次使用、想在读其他任何东西之前先拿到一份可用的蒸馏报告的人。完成一次性安装后，下面每条命令都离线运行，使用内置的 mock 训练适配器和 mock 评测目标；不需要 GPU、不需要权重、不需要任何 API key。

**这一页是五分钟的 mock 版本。** 想在自有硬件上真实训练 — Apple 芯片、带 NVIDIA GPU 的 Linux、把结果放到网关后面服务并评测 — 请改看 [TRAINING.md](TRAINING.md)：它从同样的安装步骤开始，再加上训练依赖、模型权重和一次模型下载。

## 前置条件

- **Node.js 18+** — 运行 CLI、Studio 界面和项目脚手架需要。
- **Python 3.10+** — 运行 Python 引擎和服务端需要。**macOS 系统自带的 `python3` 是 3.9**，版本不够：先执行 `python3 --version`，若显示 3.9，请先安装 Python 3.10 或更新版本（从 [python.org](https://www.python.org/downloads/) 下载安装包，或执行 `brew install python@3.12`），然后再次确认 `python3 --version`。用系统 3.9 执行 `pip install` 会报 `requires a different Python: 3.9.6 not in '>=3.10'`。
- **`gh` CLI（可选）** — 只有 `gh release download` 命令需要；没有 `gh` 时，到 [releases 页面](https://github.com/sparklumina/distill-studio/releases/latest) 手动下载同样的 5 个文件。
- **Docker（可选）** — 仅 Docker 路径需要。

有三条路径：一行安装脚本（最快）、手动从 Release 资产安装，或者在仓库检出里工作。选一条；路径 A 和 B 就是安装脚本自动做的同样步骤。

## 1. 安装并创建项目

### 路径 0 — 一行安装脚本（推荐）

只要 `PATH` 里有 Node.js 18+ 和 Python 3.10+：

```sh
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"
distill-studio init my-studio --template toy-nlu
cd my-studio
```

脚本把 v0.1.3 的 5 个 Release 资产下载到 `~/.local/share/distill-studio/dist`，在 `~/.local/share/distill-studio/venv` 建 Python 虚拟环境，装上两个 wheel 和两个 npm 包（`npm install -g --prefix "$HOME/.local"`，不需要 sudo），写出 `~/.local/share/distill-studio/env.sh` 并打印下一步。它不改你的 shell 配置；缺少 Node.js 18+、npm 或 Python 3.10+ 时会给出清晰提示并以非零退出 —— macOS 自带的是 Python 3.9，见[前置条件](#前置条件)和 [`docs/FAQ.md`](../FAQ.md)。选项和环境变量覆盖见 `scripts/install.sh --help`。之后直接跳到[第 3 节](#3-跑通-toy-流水线)；下面的路径 A 和步骤 2 是等价的手动做法。

### 路径 A — 从 Release 资产（手动）

每个 GitHub Release 附带 3 个 npm tarball 和 2 个 Python wheel。先下载一次；安装时会联网下载这些包声明的依赖一次，之后 mock 流程即可离线运行：

```sh
gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist
# 或者从 release 页面下载同样的 5 个文件：
# https://github.com/sparklumina/distill-studio/releases/latest
```

用生成器的 tarball 创建项目：

```sh
npx ./dist/create-distill-studio-0.1.3.tgz my-studio --template toy-nlu
cd my-studio
```

`create-distill-studio` 复制一个自包含的项目 — `distill.yaml`、一个 `domain/` 领域包、一个 README 和 `.gitignore` — 不安装任何东西。其他模板是 `structured-extract`、`chat-assistant` 和 `minimal`，用 `--template <id>` 指定。退出码 0，并打印 `Created 12 file(s)`（`toy-nlu` 模板）。

等包发布到 npm 之后，`npm create distill-studio@latest my-studio -- --template toy-nlu` 是等价的一行命令。

### 路径 B — 从仓库检出

```sh
git clone https://github.com/sparklumina/distill-studio.git
cd distill-studio
python3 -m venv .venv
. .venv/bin/activate
pip install -e ./packages/server -e ./packages/pipeline
node packages/cli/bin/distill-studio.js init my-studio --template toy-nlu
cd my-studio
```

如果你已经全局安装了 CLI，可以用 `distill-studio` 代替 `node packages/cli/bin/distill-studio.js`。

## 2. 安装 Python 引擎和 CLI

Python 引擎是两个发行包，CLI 和 Studio 界面是两个独立的 npm 包。registry 发布之前，从第 1 步下载的 Release 资产安装（在项目目录 `my-studio` 里，下载的 `dist/` 是 `../dist`）：

```sh
pip install ../dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ../dist/distill_studio_server-0.1.3-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ../dist/distill-studio-0.1.3.tgz ../dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"
# npm 全局目录本来就对当前用户可写时，直接 npm install -g 也可以；系统级安装可用 sudo npm install -g。
# 发布到 PyPI 和 npm 之后等价于：
#   pip install distill-studio-server distill-studio-pipeline
#   npm install -g distill-studio @sparklumina/distill-studio
```

`--prefix "$HOME/.local"` 把两个 npm 包装在主目录下，不需要管理员权限。安装时会从 registry 下载它们声明的依赖（`yaml`；`react`、`react-dom`、`react-router-dom`）一次，Python wheel 会拉取 `pydantic`、`PyYAML`、`fastapi`、`uvicorn` 和 `httpx`；之后就绪后，mock 流水线和 Studio 不需要网络。

`pip install --find-links ../dist distill-studio-server distill-studio-pipeline` 安装的是同样的两个 wheel。两个 npm 包都装上后，`distill-studio serve` 会自动找到并托管 Studio 界面，无论它们是全局安装还是在项目的 `node_modules` 下。没有 web 包时，`serve` 仍然启动 API，`/` 返回一段 JSON 提示，说明该装什么。

在仓库检出里，第一条 `pip install` 换成 `pip install -e ../packages/server -e ../packages/pipeline`。如果引擎装在虚拟环境里，让 CLI 指向那个解释器：

```sh
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"
```

确认环境。退出码 0 表示所有必需项都是 `ok`；对这次 mock 演示来说，`gpu`、`model_weights` 和 `vllm` 是 `warn` 也正常。

```sh
distill-studio doctor --json
```

## 3. 跑通 toy 流水线

在项目目录里执行：

```sh
distill-studio validate
```

退出码 0 打印 `Configuration is valid: <path>`。配置错误退出 2，并指出要改的字段。

```sh
distill-studio data freeze --name toy-v1 --source template:toy-nlu
```

退出码 0 会把内置数据冻结成一个按内容寻址的数据版本。JSON 里给出类似 `v-935968af447639` 的版本号和一份守卫摘要，6 项检查全部通过。

```sh
distill-studio run --adapter mock
```

退出码 0 表示 run 跑完且所有门禁通过。toy NLU 数据在 30 条 heldout 上命中 28 条，通过率 0.9333，对应 `pass_rate` 门禁（`>= 0.85`）。退出码 3 表示 run 跑完了但有门禁没通过。

```sh
distill-studio report
```

退出码 0 会重新生成 `work/reports/<run-id>/REPORT.md` 和 `report.json`。Markdown 报告先给结论，再给数字、门禁表和失败样例。

以上命令都接受 `--json`，并只打印一个信封：

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "run",
  "stage": null,
  "error": null,
  "artifacts": ["reports/run-.../REPORT.md", "..."],
  "next": ["..."],
  "data": { "run_id": "run-...", "verdict": "pass" }
}
```

## 4. 打开 Studio（可选）

```sh
distill-studio serve
```

Studio API 和界面默认监听 <http://127.0.0.1:8427>（`service.host` / `service.port`）。这是一条前台长驻命令，不是 `--json` 命令。`distill-studio gateway` 在 `inference.port`（8440）上启动 OpenAI 兼容端点。Studio Web 界面目前仅提供简体中文；CLI、`--json` 输出、REST API 和生成的报告为英文。

当 `serve` 找到已安装的 `@sparklumina/distill-studio`、含 `index.html` 的 `service.static_dir`，或仓库里的 `packages/web/dist` 时，它会自动托管界面。用 `--static-dir <dir>` 或 `DISTILL_STUDIO_STATIC_DIR` 指向自定义构建。在仓库检出里先跑一次 `npm run build`，构建产物就会被自动找到，不需要改配置。

## 接下来做什么

上面的 mock run 证明了工具链是通的。从 [TRAINING.md](TRAINING.md) 里挑下一个场景：

| 场景                              | 你要做的事                                                     | 位置                                                                           |
| --------------------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 0. 准备机器                       | 安装、`doctor`、第一次 mock run                                | [TRAINING.md 场景 0](TRAINING.md#场景-0--准备机器看清全貌)                     |
| 1. 在 Mac 上训练                  | 在 Apple 芯片上用 MPS 跑真实 `sft`，产出 checkpoint 和 metrics | [TRAINING.md 场景 1](TRAINING.md#场景-1--没有-nvidia-gpu-的-mac慢但真实的训练) |
| 2. 在 Linux + NVIDIA 上训练并服务 | CUDA 上跑 SFT、vLLM 推理线、网关、评测 checkpoint              | [TRAINING.md 场景 2](TRAINING.md#场景-2--linux--nvidia-gpu训练服务评测)        |
| 3. 接入智能体                     | skill/AGENTS.md 安装器、MCP 服务、提示词                       | [AGENT-GUIDE.md](AGENT-GUIDE.md)                                               |

- [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md) — 把工作台交给编码智能体：harness 接法、MCP、提示词。
- [`docs/CONCEPTS.md`](../CONCEPTS.md) — 一个 run、一个数据版本和一道门禁如何组合（英文）。
- [`docs/CONFIG.md`](../CONFIG.md) — 每个 `distill.yaml` 键及默认值。
- [`docs/API.md`](../API.md) — Studio HTTP API 与 CLI/MCP 信封。
- [`docs/HARNESSES.md`](../HARNESSES.md) 和 [`docs/MCP.md`](../MCP.md) — 从智能体驱动同一套流程。
- [`docs/FAQ.md`](../FAQ.md) — 常见安装失败及其修法。
