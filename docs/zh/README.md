<div align="center">

<h1>Distill Studio</h1>

**把大模型的能力蒸馏进你自己的端侧小模型，把炼丹交给编码智能体。**

<p align="center">
  <a href="../../LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a> <a href="https://github.com/sparklumina/distill-studio/releases/latest"><img src="https://img.shields.io/badge/release-v0.1.3-green.svg" alt="Release: v0.1.3"></a> <img src="https://img.shields.io/badge/node-18%2B-3c873a.svg" alt="Node.js 18+"> <img src="https://img.shields.io/badge/python-3.10%2B-3776ab.svg" alt="Python 3.10+">
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#agent-驱动">Agent 驱动</a> · <a href="#为什么做-distill-studio">为什么选我们</a> · <a href="#参与共创">参与共创</a>
</p>

[English](../../README.md) | **简体中文**

</div>

Distill Studio 是一个自托管、智能体原生的端侧模型蒸馏工作台：选一个小基座模型，带上你自己的数据，让编码智能体驱动 8 阶段流水线 —— 可选教师扩写、训练、评测、门禁、报告 —— 再把结果挂在 OpenAI 兼容网关后面。不需要账号，没有遥测。

<img src="../assets/agent-demo.gif" width="820" alt="真实 0.1.3 演示：左侧终端是真实的 CLI 与网关输出，右侧是 Studio 的评测门禁页面">

## 为什么做 Distill Studio？

大厂 API 很贵、很慢、数据不能出域；通用微调脚本散落一地，评没标准、全靠人肉盯盘。Distill Studio 的答案很直接：**把大模型的智慧蒸馏进你自己的端侧小模型，把繁琐的炼丹托管给编码智能体，数据、权重、算力 100% 归你自己。**

| 你在意的   | 托管闭源 API                   | 传统微调炼丹                                       | Distill Studio                                                       |
| ---------- | ------------------------------ | -------------------------------------------------- | -------------------------------------------------------------------- |
| 成本       | 按量计费，越用越贵             | 时间耗在拼脚本和盯盘上                             | 一次蒸馏，之后跑在自己选定的硬件上                                   |
| 延迟       | 每次请求都要过公网，首字看网络 | 没有统一的评测口径，快慢说不清                     | 端侧小模型在本地响应，延迟由你的硬件决定                             |
| 断网       | 直接瘫痪                       | 流程靠人拼，离线也难复用                           | mock 闭环完全离线；真实训练只差一次性权重下载                        |
| 数据       | 数据要出域                     | 数据在本地，版本却理不清                           | 数据、权重、算力 100% 在自己手里                                     |
| 掌控       | 随时可能涨价、限流、停服       | 脚本散落一地，换个人就接不住                       | 开源 MIT，配方、门禁、报告、血缘全部可审计                           |
| 谁在干活   | 厂商的黑盒                     | 你自己，靠人肉盯盘调参                             | 编码智能体驱动 8 阶段流水线，门禁不过自己读报告、调优、重跑          |

- **本地优先**：一切都跑在你的机器或你的服务器上。不需要账号，没有遥测。
- **自带算力和权重**：我们提供预设、配方和下载指引；权重由你下载，训练在你的硬件上跑。不内置任何云端模型密钥。
- **智能体原生**：一个 MCP 服务、一套 JSON CLI，以及 skill/AGENTS.md 安装器，覆盖 Claude Code、Codex、WorkBuddy、DeepSeek 和任何能执行命令的 harness。
- **两条受支持的流程**：纯 SFT（NLU / 抽取）和完整的蒸馏闭环（data → render → mix/synthesize → train → eval → gate → report → serve）。

## Agent 驱动

把整个工作台交给你的编码智能体 —— 你只提需求，它自己跑完闭环。先装好 Distill Studio（[快速开始](#快速开始)，或 [Docker 镜像](#docker)），再任选一种接入方式：

1. **安装 skill 或引导块**：

   ```sh
   distill-studio skills install --for claude    # 或：codex | workbuddy | deepseek | all
   ```

2. **或者注册 MCP 服务**（`distill-studio mcp`，16 个 `ds_*` 工具），写进智能体的 stdio MCP 配置：

   ```json
   {
     "mcpServers": {
       "distill-studio": {
         "command": "distill-studio",
         "args": ["mcp"]
       }
     }
   }
   ```

然后贴一个任务提示词：

```text
用 distill-studio 在 ./demo 建一个 toy-nlu 项目，把 mock 流水线端到端跑完，告诉我门禁结论和报告在哪里。
```

智能体会读 skill 或调用 MCP 工具，用非交互 CLI 的 `--json` 执行，把结论和产物路径回报给你。门禁不过时，它读 `REPORT.md` 和失败样例，改配置、换数据或调判分器后重跑，直到门禁通过，再把模型挂到网关后面：

```mermaid
flowchart LR
    H["你：提一条需求"] --> A["编码智能体"]
    A --> P["8 阶段流水线"]
    P --> G{"门禁通过？"}
    G -->|"否：读 Report、调优、重跑"| P
    G -->|"是"| W["OpenAI 兼容网关<br/>distill-studio gateway :8440"]
    A -.->|"skills install / MCP ds_* / CLI --json"| P
```

`ingest → synthesize（可选教师扩写）→ render → mix → train → eval → gate → report → serve / gateway`

评测看板与门禁、训练进度与血缘：

| 评测看板与门禁                                                                        | 训练进度与血缘                                                             |
| ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| <img src="../assets/eval.png" width="480" alt="评测看板：门禁结论与各项指标">         | <img src="../assets/train.png" width="480" alt="训练进度与血缘">           |

两条流程都受支持：直接喂自有数据做垂直 SFT，或者接云端 / 本地教师模型做合成扩写与 LLM 判分。4 条可直接用的提示词（mock 闭环、修配置、真实训练、云端教师 / 判分）、各 harness 的接法与 Claude Code 的真实会话实测记录都在 [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md)。

## 快速开始

前置条件只有 **Node.js 18+** 和 **Python 3.10+** —— 安装脚本会自己检查，缺什么会告诉你装什么。下面的 mock 闭环不需要 GPU、模型权重或 API key，5 分钟跑通一个通过的门禁。

```sh
# 1. 一行安装：下载 v0.1.3 的 Release 资产，建 Python venv，装 CLI 和 Studio 界面
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"   # 安装脚本写好的环境文件（也可以手动 export 两条变量）

# 2. 建项目 → 冻结数据 → 跑流水线 → 看报告
distill-studio init my-studio --template toy-nlu && cd my-studio
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report

# 3. 打开 Studio 和 OpenAI 兼容网关
distill-studio serve      # Studio：http://127.0.0.1:8427
distill-studio gateway    # OpenAI 兼容网关：http://127.0.0.1:8440
```

mock 适配器会在 30 条 heldout 上命中 28 条（93.3%），门禁 1/1 通过，`report` 写出 `work/reports/<run-id>/REPORT.md`。`gateway` 默认是 `mock` 推理线，服务的模型名是 `toy-nlu`；即使是 mock 线也需要密钥文件 —— 没有它所有 `/v1/*` 调用一律返回 401 —— 首次使用前执行一次 `distill-studio-gateway -c ./distill.yaml --init-keys` 生成密钥（source 过 `env.sh` 后该命令就在 `PATH` 上；密钥只打印一次，不要提交），客户端调用时带 `Authorization: Bearer <infer key>`。

> **网络说明：** 安装时会联网下载这些包声明的依赖，且只下载一次 —— CLI 需要 `yaml`；Studio 界面需要 `react`、`react-dom`、`react-router-dom`；Python wheel 需要 `pydantic`、`PyYAML`、`fastapi`、`uvicorn`、`httpx` 和 `distill-studio-pipeline`。之后就绪后，mock 流水线和 Studio 可以离线运行。

<details>
<summary>📦 展开查看分包说明 / 常见问题</summary>

**安装脚本做了什么。** `scripts/install.sh` 检查 `curl`（或 `wget`）、`tar`、Node.js 18+、npm 和 Python 3.10+，把 v0.1.3 的 5 个 Release 资产直接下载到 `~/.local/share/distill-studio/dist`（不走 GitHub API），在 `~/.local/share/distill-studio/venv` 建 Python 虚拟环境装两个 wheel，用 `npm install -g --prefix "$HOME/.local"` 装 CLI 和 Studio 界面（不需要 sudo），写出 `~/.local/share/distill-studio/env.sh` 并打印下一步。它不改你的 shell 配置文件，可以重复运行。选项：`--version <x.y.z>` 装其他版本、`--from-dir <目录>` 用本地已下载的 5 个资产离线安装、`--help`。环境变量：`DISTILL_STUDIO_VERSION`、`DISTILL_STUDIO_BASE_URL`、`DISTILL_STUDIO_HOME`、`DISTILL_STUDIO_PREFIX`、`DISTILL_STUDIO_PYTHON`。

**分包说明。** 每个 GitHub Release 附带 5 个安装包，在所有操作系统上都是同一组文件 —— **5 个包全都跨平台**（macOS Intel 和 Apple 芯片、Linux x86_64 和 arm64、Windows 的 WSL2 都可以用同一份）：Python wheel 是纯 Python（`py3-none-any`），npm tarball 是纯 JavaScript。没有按操作系统区分的下载文件。

| Release 文件 | 包 | 是什么 | 谁需要 |
| --- | --- | --- | --- |
| `distill-studio-0.1.3.tgz` | `distill-studio` | 命令行工具：`init`、`doctor`、`validate`、`data`、`run`、`report`、`serve`、`gateway`、`skills install`、`mcp` | 所有人 —— 快速开始、脚本和编码智能体的入口 |
| `sparklumina-distill-studio-0.1.3.tgz` | `@sparklumina/distill-studio` | Studio Web 界面和可嵌入的界面库 | 所有跟着快速开始做的人 —— 装上后 `distill-studio serve` 会自动托管界面（只做 CLI 或只给智能体用时可省） |
| `create-distill-studio-0.1.3.tgz` | `create-distill-studio` | 项目脚手架，内置 4 个模板（`toy-nlu`、`structured-extract`、`chat-assistant`、`minimal`） | 要新建项目的人 |
| `distill_studio_pipeline-0.1.3-py3-none-any.whl` | `distill-studio-pipeline` | Python 引擎：数据版本、八阶段流水线、训练/评测/门禁阶段、适配器和判分器 | 所有人 —— 每条 CLI 命令都需要 |
| `distill_studio_server-0.1.3-py3-none-any.whl` | `distill-studio-server` | Python 服务端：Studio API、推理网关和 supervisor | 所有跟着快速开始做的人 —— `serve` 和 `gateway` 需要 |
| `Source code (zip)` / `Source code (tar.gz)` | — | GitHub 自动附加的仓库源码快照 | 只给贡献者和本地 Docker 构建用 —— **普通安装请忽略** |

**状态 — v0.1.3 已发布。** toy 演示、CLI、Studio 界面和 API、推理网关、流水线和智能体接口都能按 version-1 配置契约端到端跑通。容器镜像已发布在 GHCR：`ghcr.io/sparklumina/distill-studio:0.1.3`（仅 `linux/amd64`，每次发布只打确切版本号）。npm registry 和 PyPI **尚未发布** —— 请先从 Release 资产或 `scripts/install.sh` 安装；等这些包发布到 registry 后，registry 命令与之一致（见 [`docs/RELEASE.md`](../RELEASE.md)）。

**手动下载与安装（不用脚本）。** 典型用户是 5 个全下：

```sh
gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist
# 或者从 https://github.com/sparklumina/distill-studio/releases/latest 下载同样的 5 个文件
```

`gh` CLI 是可选的，只有 `gh release download` 需要它。Docker 镜像是另一条路径（`ghcr.io/sparklumina/distill-studio:0.1.3`，仅 `linux/amd64`），见 [Docker](#docker)。

手动安装（免 sudo）：

```sh
# 1. Python 引擎（两个 wheel，装进你要用的解释器）
python3 -m venv .venv && . .venv/bin/activate
pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl

# 2. CLI + Studio 界面（两个 npm tarball），不需要 sudo
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"

# 3. 创建项目（生成器本身离线，不安装任何东西）
npx ./dist/create-distill-studio-0.1.3.tgz my-studio --template toy-nlu
cd my-studio

# 4. 校验、冻结数据、跑流水线、读报告、打开 Studio
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"   # 如果 venv 不是你的默认 python3
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report
distill-studio serve        # http://127.0.0.1:8427
```

**macOS 系统自带的 `python3` 是 3.9。** 版本不够：先执行 `python3 --version`，若显示 3.9，请先安装 Python 3.10 或更新版本（从 [python.org](https://www.python.org/downloads/) 下载安装包，或执行 `brew install python@3.12`），然后再次确认 `python3 --version`。用系统 3.9 执行 `pip install` 会报 `requires a different Python: 3.9.6 not in '>=3.10'`；`scripts/install.sh` 遇到这种情况会直接给出提示并以非零退出。也可以用 `DISTILL_STUDIO_PYTHON=/path/to/python3.10` 指定解释器。

**其他安装方式（默认不需要 sudo）。** `--prefix "$HOME/.local"` 把两个 npm 包装在你自己的主目录下，不需要管理员权限；把 `$HOME/.local/bin` 加进 `PATH` 后 `distill-studio` 就在路径里了。如果你的 npm 全局目录本来就对当前用户可写，直接 `npm install -g ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz` 也可以。系统级安装可以用 `sudo npm install -g ...`，或者装在项目内：

```sh
npm install --prefix .tools ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$PWD/.tools/node_modules/.bin:$PATH"
```

**`gh` CLI（可选）** 只有 `gh release download` 需要；**Docker（可选）** 仅 [Docker](#docker) 路径需要；Windows 用户请在 WSL2 里运行引擎和 CLI —— 见 [`docs/FAQ.md`](../FAQ.md#windows-and-wsl)。

**界面语言说明：** Studio Web 界面目前仅提供简体中文；CLI、`--json` 输出、REST API 和生成的报告（`REPORT.md`）为英文。

**你应该看到：**

- `validate` 退出码 0，打印 `Configuration is valid: …`。
- `data freeze` 写出一个按内容寻址的数据版本和 6 项全部通过的守卫检查。
- `run --json` 退出码 0：**heldout 30 条命中 28 条，通过率 0.9333**，**门禁 1/1** 通过。
- `report` 写出 `work/reports/<run-id>/REPORT.md` 和 `report.json`。
- `serve` 在 <http://127.0.0.1:8427> 启动 Studio API 和界面。

**tarball 与 registry 的等价关系。** 在 registry 发布之前，tarball 和 wheel 就是安装路径。等这些包发布到 npm 和 PyPI 之后，等价命令是 `npm create distill-studio@latest my-studio -- --template toy-nlu`、`pip install distill-studio-server distill-studio-pipeline` 和 `npm install -g distill-studio @sparklumina/distill-studio`；下载好的 wheel 也可以用 `pip install --find-links ./dist distill-studio-server distill-studio-pipeline` 安装。

生成器是离线的：它复制一个模板（toy NLU、结构化抽取、聊天助手或 minimal），自己不安装任何东西。`distill-studio` 是 CLI，`@sparklumina/distill-studio` 提供 Studio 界面；两个都装上，`serve` 就能自动托管界面。toy 模板里的 mock 适配器不需要 GPU 就能跑完整个 run，门禁在 30 条 heldout 上通过 28 条（0.9333）。长版本（包括从仓库检出开始的路径）见 [`docs/zh/QUICKSTART.md`](QUICKSTART.md)；模板说明见 [`templates/README.md`](../../templates/README.md)。

</details>

## 垂直场景

大厂 API 贵、慢、数据不能出域的时候，用 Distill Studio 在自己的卡上炼一个专属的快动作小模型。下面 4 张卡片对应仓库里真实存在的模板和预设，一条 `init` 就能起步：

| 场景 | 一句话价值 | 模板 · 预设 | 从哪开始 |
| --- | --- | --- | --- |
| **智能家居 / 穿戴端侧 NLU** | 12 个意图加槽位，把 `domain/` 换成你自己的意图表，就能炼一个专属的端侧 NLU 小模型 | `toy-nlu` · `qwen3.5-0.8b`（更省可用 `qwen3-0.6b`） | `distill-studio init home-nlu --template toy-nlu --preset qwen3.5-0.8b` · [模板说明](../../templates/toy-nlu/README.md) |
| **私有数据 JSON 抽取** | 发票 / 订单 6 个字段（`order_id`、`date`、`currency`、`total`、`vendor`、`status`），数据不出本地 | `structured-extract` · `qwen3.5-0.8b` | `distill-studio init extract --template structured-extract --preset qwen3.5-0.8b` · [模板说明](../../templates/structured-extract/README.md) |
| **垂直领域轻量客服** | 三意图 `answer` / `tool_call` / `unsupported`，外加工具与参数槽位，把 FAQ 和工具接进端侧小模型 | `chat-assistant` · `qwen3.5-2b` | `distill-studio init support --template chat-assistant --preset qwen3.5-2b` · [模板说明](../../templates/chat-assistant/README.md) |
| **边缘设备意图路由** | 一条 `note` 意图的最小起步包，或在 `toy-nlu` 上扩意图；把请求分给正确的设备或服务 | `minimal` 起步或 `toy-nlu` 扩展 · `qwen3-1.7b` / `qwen3.5-2b` | `distill-studio init router --template minimal --preset qwen3-1.7b` · [模板说明](../../templates/minimal/README.md) |

`distill-studio init --template minimal` 只写 `distill.yaml`；想要带 1 条 `note` 意图和少量种子数据的可运行起步包，用 `npx "file:$HOME/.local/share/distill-studio/dist/create-distill-studio-0.1.3.tgz" router --template minimal --preset qwen3-1.7b`（手动安装且资产在 `./dist` 时等价写法是 `npx ./dist/create-distill-studio-0.1.3.tgz router --template minimal --preset qwen3-1.7b`），或者直接从 `toy-nlu` 起步再改意图。预设一共有 8 个，覆盖 0.6B–4B，列表和下载命令见 [`presets/README.md`](../../presets/README.md)。mock 闭环 5 分钟跑通；真实 SFT 的时间取决于硬件和预设，步骤见 [`docs/zh/TRAINING.md`](TRAINING.md)。

### 真代码片段：三个扩展点

**自定义 Python 判分器** —— 在 `domain/judges/strict.py` 写一个 `score(sample, prediction)`，然后在 `distill.yaml` 的 eval 阶段选它：

```python
import json


def score(sample, prediction):
    try:
        payload = json.loads(prediction)
    except ValueError:
        return {"passed": False, "score": 0.0, "reason": "not JSON"}
    ok = payload.get("intent") == sample.get("intent")
    return {"passed": ok, "score": 1.0 if ok else 0.0, "reason": "intent match"}
```

```yaml
stages:
  - { id: eval, kind: builtin, judge: strict }
```

`judges/strict.yaml` 也要保留：即使同名 `.py` 在运行时覆盖了它，领域包加载器仍会校验默认判分器有对应的 YAML 文件。

**零代码训练适配器** —— 把你现有的训练脚本接进来：argv 列表直接执行（不经过 shell），工作目录是 `work/runs/<run-id>`；脚本以 0 退出、让 `<out>` 非空，并写出至少含 `status` 的 `metrics.json`。脚本路径要写绝对路径：

```yaml
training:
  adapter: command
  command: [python3, /absolute/path/to/train_stub.py, --out, '{out}']
```

**把 Studio 嵌进你自己的页面** —— 一行 `mount()`；`token` 只留在内存里，`initialPath` 只接受同文档路径：

```js
import { mount } from '@sparklumina/distill-studio/embed';

const handle = mount(document.getElementById('studio'), {
  baseUrl: 'http://127.0.0.1:8427',
  token: 'optional-bearer-token', // 只留在内存，不持久化
  initialPath: '/eval',
  theme: { accent: '#8a5a3b', radius: '10px' },
});
handle.unmount();
```

契约与完整示例见 [`docs/EXTENDING.md`](../EXTENDING.md) 的 [训练适配器](../EXTENDING.md#training-adapters)、[判分器](../EXTENDING.md#judges) 与 [嵌入 Studio 界面](../EXTENDING.md#embedding-the-studio-ui) 三节。

<details>
<summary>🧩 展开查看全部扩展点 / 按场景选择</summary>

**扩展点总表。** 每一层都有文档化的扩展点 —— 零代码配置、领域包里的文件、Python entry point，或者 HTTP/JS 接口：

| 扩展点 | 可选方式 | 契约 / 入口 | 文档 |
| --- | --- | --- | --- |
| 训练适配器 | `mock`、`sft`、`command`（零代码，跑你自己的 argv），或 Python 包 | `distill_studio.train_adapter` entry point；YAML 里的 `command` 适配器 | [`docs/EXTENDING.md`](../EXTENDING.md#training-adapters)、[`docs/ADAPTERS.md`](../ADAPTERS.md) |
| 推理适配器 | `mock`、`vllm`、`openai_proxy`，或自己的工厂函数 | `distill_studio.inference_adapter` entry point | [`docs/EXTENDING.md`](../EXTENDING.md#inference-adapters) |
| 判分器 | rule YAML、Python `score(sample, prediction)`、LLM judge | `distill_studio.judge` entry point 或 `judges/<name>.py` | [`docs/EXTENDING.md`](../EXTENDING.md#judges) |
| 校验器 | `schema`、`dedupe`、`leak_check`、`no_new_facts`，或自己的 | `distill_studio.validator` entry point | [`docs/EXTENDING.md`](../EXTENDING.md#validators) |
| 阶段 runner | `distill.yaml` 里的自定义 stage id | `distill_studio.stage_runner` entry point | [`docs/EXTENDING.md`](../EXTENDING.md#stage-runners) |
| Providers、教师合成、LLM 判分、云端评测 | OpenAI 兼容端点、`synthesize` 阶段、`judge.kind: llm`、`eval.target: openai_proxy` | `distill.yaml` 里的 `models.providers[]` | [`docs/CLOUD.md`](../CLOUD.md)、[`docs/EXTENDING.md`](../EXTENDING.md#providers) |
| 领域包 | 你的数据、意图、槽位、提示词和判分器 | 与 `distill.yaml` 同级的 `domain/` | [`docs/EXTENDING.md`](../EXTENDING.md#domain-packs)、[`docs/CONFIG.md`](../CONFIG.md) |
| Studio REST API | 任意 HTTP 客户端、看板或脚本 | `/openapi.json` 的 OpenAPI 与 `/docs` 交互文档 | [`docs/API.md`](../API.md)、[`docs/EXTENDING.md`](../EXTENDING.md#studio-rest-api) |
| 前端嵌入 | 把 Studio 挂进你自己的页面 | `import { mount } from '@sparklumina/distill-studio/embed'` — `mount(el, { baseUrl, token, initialPath, theme })` | [`docs/EXTENDING.md`](../EXTENDING.md#embedding-the-studio-ui) |
| MCP 服务 | 智能体工具集成 | `distill-studio mcp`，16 个 `ds_*` 工具，schema 在 `mcp/tools.json` | [`docs/MCP.md`](../MCP.md)、[`docs/EXTENDING.md`](../EXTENDING.md#mcp-server) |
| CLI 脚本化 | shell、CI 和智能体 | `--json` 信封 `{ok, exit_code, command, stage, error, artifacts, next, data}`；退出码 `0` 成功、`1` 执行失败、`2` 配置或用法错误、`3` 门禁未通过、`4` 环境缺失 | [`docs/EXTENDING.md`](../EXTENDING.md#cli-json-envelope-and-exit-codes) |

**按场景选择。**

| 场景 | 时间 | 你需要什么 | 从哪开始 |
| --- | --- | --- | --- |
| **0. 先跑通** — mock 流水线，不需要 GPU，不需要权重 | 5–10 分钟 | Node 18+、Python 3.10+ | [`docs/zh/QUICKSTART.md`](QUICKSTART.md) |
| **1. 在 Mac 上训练** — 在 Apple 芯片上用真实的 `sft` 适配器（MPS），慢，但是真的训练 | 约半天，主要花在下载上 | Node 18+、Python 3.10+、`[train]` 附加依赖、模型权重（最小的预设约 1.2–1.5 GB） | [`docs/zh/TRAINING.md`](TRAINING.md#场景-1--没有-nvidia-gpu-的-mac慢但真实的训练) |
| **2. 在 Linux + NVIDIA 上训练并服务** — CUDA 上跑 SFT、vLLM 推理线、网关、评测刚训练出来的 checkpoint | 约半天 | Node 18+、Python 3.10+、NVIDIA GPU、`[train]` 附加依赖、模型权重、`mode: vllm` 推理线需要 vLLM | [`docs/zh/TRAINING.md`](TRAINING.md#场景-2--linux--nvidia-gpu训练服务评测) |
| **3. 接给编码智能体** — 安装 skill/AGENTS.md、配置 MCP、可直接用的提示词 | 10 分钟 | Node 18+、Python 3.10+、一个受支持的 harness | [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md) 与 [`docs/HARNESSES.md`](../HARNESSES.md) |

每一步的命令、预期输出和错误码都写在 `docs/zh/TRAINING.md` 里。English readers start at [`README.md`](../../README.md).

</details>

## 参与共创

打破小模型训练门槛需要社区的力量。每一层的契约都是公开的，欢迎顺手提 Issue、发 PR —— 先读 [`CONTRIBUTING.md`](../../CONTRIBUTING.md) 并跑一遍其中列出的检查；认领方向可以直接在 [`docs/ROADMAP.md`](../ROADMAP.md) 下留言。

**我们需要你一起共创什么：**

- **垂直领域 Domain Pack**：智能硬件、客服、医疗、金融、代码工具等行业的脱敏模板与判分器。
- **更多端侧 / 推理适配器**：SGLang、MLX、llama.cpp、Ollama，以及 LoRA / QLoRA 训练适配器。
- **新的端侧模型预设**：往 [`presets/models.yaml`](../../presets/models.yaml) 里加一个你验证过的基座。
- **多语言界面与可视化对比工具**：英文 Web 界面，以及更直观的模型 / 版本 / 配方对比。
- **Agent 实战玩法**：你用 Claude Code、Codex、DeepSeek 自动炼丹的 Prompt 与最佳实践（欢迎补充到 [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md) 或 [`docs/HARNESSES.md`](../HARNESSES.md)）。

**Roadmap**

- [x] 8 阶段流水线与门禁、报告
- [x] Studio Web 界面与 REST API
- [x] OpenAI 兼容网关与 supervisor
- [x] MCP 服务（16 个 `ds_*` 工具）与 `skills install`
- [x] 4 个项目模板：`toy-nlu`、`structured-extract`、`chat-assistant`、`minimal`
- [x] 8 个端侧模型预设（0.6B–4B）
- [x] Docker 镜像（GHCR，`linux/amd64`）
- [x] Claude Code 真实会话实测通过（skill 与 MCP 两条路径，25 PASS / 0 FAIL，记录见 [`docs/HARNESSES.md`](../HARNESSES.md#live-session-record--2026-12-17)）
- [ ] npm registry / PyPI 正式发布
- [ ] 更多垂直 Domain Pack
- [ ] SGLang / MLX / llama.cpp / Ollama 推理适配器
- [ ] LoRA / QLoRA 训练适配器
- [ ] 英文 Web 界面
- [ ] 真实端侧小模型（0.5B / 1.5B / 3B 级）在垂直任务上的实测对比数据与图表（还没有实测数据，不编数字）
- [ ] Codex / WorkBuddy / DeepSeek 的真实会话实测（当前仅脚本级验证）

## 它是怎么工作的

一次 run 是 8 个阶段的链条，每个阶段都连同产物和按内容寻址的数据版本记录在项目的 SQLite 血缘数据库里：

`ingest → synthesize（可选的教师扩写）→ render → mix → train → eval → gate → report`

- **数据版本**按内容寻址：相同的输入永远得到同一个版本 id，位于 `work/data/versions/` 下。
- **训练**走适配器：`mock` 用于离线演示，`sft` 用于 CUDA 或 Apple MPS 上的真实全参数 SFT，`command` 用于其他任何训练方式。
- **评测**用规则判分器、Python 判分器或 LLM 判分器给 heldout 打分，并在评测看板里展示门禁指标（截图见上方 [Agent 驱动](#agent-驱动)）。
- **门禁**把指标和阈值比较；门禁没通过也会写出报告，并以退出码 `3` 结束。
- **服务**：`distill-studio serve` 在 `127.0.0.1:8427` 托管 Studio API 和界面；`distill-studio gateway` 在 `127.0.0.1:8440` 把训练好的模型放在 OpenAI 兼容端点后面。

一切都放在项目目录里：`distill.yaml`、`domain/` 和 `work/`。见 [`docs/CONCEPTS.md`](../CONCEPTS.md)。

## Docker

单个镜像在同一源下同时提供 Studio API 和构建好的 Web 应用。镜像已发布在 GHCR：`ghcr.io/sparklumina/distill-studio:0.1.3`（仅 `linux/amd64`；0.x 版本只发布确切版本号 — 没有 `latest`）。拉取后用工作目录和配置目录运行（宿主机目录必须对 uid 10001 可写）：

```sh
git clone https://github.com/sparklumina/distill-studio.git && cd distill-studio
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
cd docker
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work -v ./config:/config \
  ghcr.io/sparklumina/distill-studio:0.1.3
```

镜像只有 `linux/amd64`。Apple 芯片上可以用 Docker Desktop 的 amd64 模拟运行，或者从仓库本地构建（`docker compose -f docker/docker-compose.yml up --build`）；Windows 请在 WSL2 里使用。挂载目录、uid 10001 所有权和环境变量见 [`docker/README.md`](../../docker/README.md)。

## 适合谁

| 你是… | 从哪开始 |
| --- | --- |
| 刚接触蒸馏 | 上面的[快速开始](#快速开始) — toy 演示不需要 GPU、权重和 API key — 或 [Docker](#docker) |
| 使用智能体 harness | [Agent 驱动](#agent-驱动) 和 [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md)，或 `distill-studio skills install --for codex\|claude\|workbuddy\|deepseek\|all` / `distill-studio mcp` — 见 [`docs/HARNESSES.md`](../HARNESSES.md) |
| 高级用户 | 从 Release 的 wheel 安装引擎（PyPI 发布后也可 `pip install distill-studio-server distill-studio-pipeline`），用 `@sparklumina/distill-studio/embed` 嵌入 Studio 界面，并阅读 [`docs/ADAPTERS.md`](../ADAPTERS.md) 和 [`docs/EXTENDING.md`](../EXTENDING.md) 的适配器契约 |

## 文档地图

- [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md) — 把工作台交给编码智能体：harness 接法、MCP、现成提示词、实测证据
- [`docs/zh/QUICKSTART.md`](QUICKSTART.md) — 第一次运行：三条入口路径、预期数字
- [`docs/zh/TRAINING.md`](TRAINING.md) — 在 Mac 或 Linux + NVIDIA 上做真实训练、服务模型、接入智能体
- [`docs/AGENT-GUIDE.md`](../AGENT-GUIDE.md)、[`README.md`](../../README.md)、[`docs/QUICKSTART.md`](../QUICKSTART.md)、[`docs/TRAINING.md`](../TRAINING.md) — 对应的英文文档
- [`docs/CONCEPTS.md`](../CONCEPTS.md) — 项目、数据版本、run、门禁、报告
- [`docs/CONFIG.md`](../CONFIG.md) — `distill.yaml` 的每个键、类型和默认值
- [`docs/API.md`](../API.md) — Studio HTTP API、鉴权和错误信封
- [`docs/DEPLOY.md`](../DEPLOY.md) — 长驻服务、Docker、CORS、升级
- [`docs/FAQ.md`](../FAQ.md) — 按错误码查最短修法
- [`docs/MCP.md`](../MCP.md) — 面向智能体的 MCP 服务
- [`docs/HARNESSES.md`](../HARNESSES.md) — 接入 Codex、Claude、WorkBuddy、DeepSeek
- [`docs/ADAPTERS.md`](../ADAPTERS.md) — 训练、推理、判分和脚本契约
- [`docs/EXTENDING.md`](../EXTENDING.md) — 写校验器、阶段 runner 和适配器插件，嵌入界面，REST API 和 CLI 信封
- [`docs/CLOUD.md`](../CLOUD.md) — 教师模型、LLM 判分和云端评测目标
- [`docs/RELEASE.md`](../RELEASE.md) — 发布流程、版本纪律和剩余的 registry 配置
- [`docs/PRD.md`](../PRD.md) — 完整产品规格
- [`docs/ROADMAP.md`](../ROADMAP.md) — 任务拆分、里程碑与共创路线
- [`CONTRIBUTING.md`](../../CONTRIBUTING.md)、[`AGENTS.md`](../../AGENTS.md) — 贡献者和智能体指南

## 许可

MIT — 见 [`LICENSE`](../../LICENSE)。

欢迎贡献：先读 [`CONTRIBUTING.md`](../../CONTRIBUTING.md) 并运行其中列出的检查。

隐私与安全：默认本地优先，没有遥测，不内置 API key；provider 密钥从你指定的环境变量读取，网关密钥文件只留在你自己的机器上。

## 一句话约定

- 所有命令都接受 `--json`，在 stdout 上只打印一个信封：`{ok, exit_code, command, stage, error, artifacts, next, data}`。
- 退出码：`0` 成功，`1` 执行失败，`2` 配置或用法错误，`3` 门禁未通过，`4` 环境缺失。
- 项目就是任何一个含 `distill.yaml` 的目录；`work/` 保存数据版本、run、评测和报告。
- 不要把 `config/keys.json` 提交到版本库，也不要把真实密钥写进文档、截图或聊天里。
