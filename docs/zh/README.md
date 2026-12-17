# Distill Studio

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](../../LICENSE)
[![Release: v0.1.0](https://img.shields.io/badge/release-v0.1.0-green.svg)](https://github.com/sparklumina/distill-studio/releases/latest)
![Node.js 18+](https://img.shields.io/badge/node-18%2B-3c873a.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)

[English](../../README.md) | **简体中文**

**面向智能体、在自有算力上运行的边缘快动作模型蒸馏工作台。**

Distill Studio 是一个自托管的蒸馏工作台：选一个小基座模型，带上你自己的数据，可选地让教师模型（云端、OpenAI 兼容或你自己的）帮你扩写和标注，在你自己的 GPU 或本地 mock 上训练，用门禁做评测，然后把结果放在 OpenAI 兼容网关后面提供服务 — 全部在一个 Web 界面里可见，也可以由智能体端到端驱动。

- **本地优先**：一切都跑在你的机器或你的服务器上。不需要账号，没有遥测。
- **自带算力和权重**：我们提供预设、配方和下载指引；权重由你下载，训练在你的硬件上跑。不内置任何云端模型密钥。
- **智能体原生**：一个 MCP 服务、一套 JSON CLI，以及 skill/AGENTS.md 安装器，覆盖 Codex、Claude、WorkBuddy、DeepSeek harness 和任何能执行命令的 harness。
- **两条受支持的流程**：纯 SFT（NLU / 抽取）和完整的蒸馏闭环（data → render → mix/synthesize → train → eval → gate → report → serve）。

<img src="../assets/overview.png" width="720" alt="Distill Studio 概览页：项目状态、数据版本、run 和门禁">

| 报告                                                                  | 训练                                                                 |
| --------------------------------------------------------------------- | -------------------------------------------------------------------- |
| <img src="../assets/report.png" width="360" alt="run 报告页">         | <img src="../assets/train.png" width="360" alt="训练进度页">         |

> **状态 — v0.1.0 已发布。** toy 演示、CLI、Studio API、推理网关和智能体接口都能按 version-1 配置契约端到端跑通。每个 GitHub Release 附带 **5 个离线安装包**：3 个 npm tarball（`distill-studio`、`@sparklumina/distill-studio`、`create-distill-studio`）和 2 个 Python wheel（`distill-studio-server`、`distill-studio-pipeline`）。npm registry、PyPI 和 GHCR 容器镜像**尚未发布** — 等待维护者完成账号配置（见 [`docs/RELEASE.md`](../RELEASE.md)）。**请按下面的快速开始从 Release 资产安装**；这些包发布到 registry 之后，registry 命令与之等价。

## 快速开始

五分钟，下载完成后完全离线：不需要 GPU、不需要模型权重、不需要 API key。

```sh
# 1. 下载 v0.1.0 的 Release 资产（npm tarball + Python wheel）
gh release download v0.1.0 -R sparklumina/distill-studio -D ./dist
#    或者从 release 页面下载同样的 5 个文件：
#    https://github.com/sparklumina/distill-studio/releases/latest
# 2. Python 引擎（两个 wheel，装进你要用的解释器）
python3 -m venv .venv && . .venv/bin/activate
pip install ./dist/distill_studio_pipeline-0.1.0-py3-none-any.whl ./dist/distill_studio_server-0.1.0-py3-none-any.whl
# 3. CLI + Studio 界面（两个 npm tarball）
npm install -g ./dist/distill-studio-0.1.0.tgz ./dist/sparklumina-distill-studio-0.1.0.tgz
# 4. 创建项目（离线，不访问网络）
npx ./dist/create-distill-studio-0.1.0.tgz my-studio --template toy-nlu
cd my-studio
# 5. 校验、冻结数据、跑流水线、读报告、打开 Studio
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"   # 如果 venv 不是你的默认 python3
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report
distill-studio serve        # http://127.0.0.1:8427
```

你应该看到：

- `validate` 退出码 0，打印 `Configuration is valid: …`。
- `data freeze` 写出一个按内容寻址的数据版本和 6 项全部通过的守卫检查。
- `run --json` 退出码 0：**heldout 30 条命中 28 条，通过率 0.9333**，**门禁 1/1** 通过。
- `report` 写出 `work/reports/<run-id>/REPORT.md` 和 `report.json`。
- `serve` 在 <http://127.0.0.1:8427> 启动 Studio API 和界面。

在 registry 发布之前，tarball 和 wheel 就是安装路径。等这些包发布到 npm 和 PyPI 之后，等价命令是
`npm create distill-studio@latest my-studio -- --template toy-nlu`、
`pip install distill-studio-server distill-studio-pipeline` 和
`npm install -g distill-studio @sparklumina/distill-studio`；下载好的 wheel 也可以用
`pip install --find-links ./dist distill-studio-server distill-studio-pipeline` 安装。

生成器是离线的：它复制一个模板（toy NLU、结构化抽取、聊天助手或 minimal），自己不安装任何东西。`distill-studio` 是 CLI，`@sparklumina/distill-studio` 提供 Studio 界面；两个都装上，`serve` 就能自动托管界面。toy 模板里的 mock 适配器不需要 GPU 就能跑完整个 run，门禁在 30 条 heldout 上通过 28 条（0.9333）。长版本（包括从仓库检出开始的路径）见 [`docs/zh/QUICKSTART.md`](QUICKSTART.md)。Windows 用户请在 WSL2 里运行引擎和 CLI — 见 [`docs/FAQ.md`](../FAQ.md#windows-and-wsl)。

## 按场景选择

| 场景 | 时间 | 你需要什么 | 从哪开始 |
| --- | --- | --- | --- |
| **0. 先跑通** — mock 流水线，不需要 GPU，不需要权重 | 5–10 分钟 | Node 18+、Python 3.10+ | [`docs/zh/QUICKSTART.md`](QUICKSTART.md) |
| **1. 在 Mac 上训练** — 在 Apple 芯片上用真实的 `sft` 适配器（MPS），慢，但是真的训练 | 约半天，主要花在下载上 | Node 18+、Python 3.10+、`[train]` 附加依赖、模型权重（最小的预设约 1.2–1.5 GB） | [`docs/zh/TRAINING.md`](TRAINING.md#场景-1--没有-nvidia-gpu-的-mac慢但真实的训练) |
| **2. 在 Linux + NVIDIA 上训练并服务** — CUDA 上跑 SFT、vLLM 推理线、网关、评测刚训练出来的 checkpoint | 约半天 | Node 18+、Python 3.10+、NVIDIA GPU、`[train]` 附加依赖、模型权重、`mode: vllm` 推理线需要 vLLM | [`docs/zh/TRAINING.md`](TRAINING.md#场景-2--linux--nvidia-gpu训练服务评测) |
| **3. 接给编码智能体** — 安装 skill/AGENTS.md、配置 MCP、可直接用的提示词 | 10 分钟 | Node 18+、Python 3.10+、一个受支持的 harness | [`docs/zh/AGENT.md`](AGENT.md) 与 [`docs/HARNESSES.md`](../HARNESSES.md) |

每一步的命令、预期输出和错误码都写在 `docs/zh/TRAINING.md` 里。

## 接给编码智能体

- **安装 skill 或引导块**：

  ```sh
  distill-studio skills install --for claude     # 或：codex | workbuddy | deepseek | all
  distill-studio skills install --for claude --project --dry-run --json
  ```

- **注册 MCP 服务**：`distill-studio mcp` 通过 stdio 讲 JSON-RPC 2.0，暴露与 CLI 共享的 16 个 `ds_*` 工具（`--json` 信封，同样的退出码）。
- **来源**：skill 在 [`skills/distill-studio/SKILL.md`](../../skills/distill-studio/SKILL.md)；[`AGENTS.md`](../../AGENTS.md) 是智能体在本仓库工作的契约。
- **指南**：[`docs/zh/AGENT.md`](AGENT.md)（中文摘要）、[`docs/HARNESSES.md`](../HARNESSES.md)（逐 harness 安装、自检、真实会话检查）和 [`docs/MCP.md`](../MCP.md)（工具、传输、示例）。

## 二次开发与扩展接口

每一层都有文档化的扩展点 — 零代码配置、领域包里的文件、Python entry point，或者 HTTP/JS 接口：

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

## 它是怎么工作的

一次 run 是 8 个阶段的链条，每个阶段都连同产物和按内容寻址的数据版本记录在项目的 SQLite 血缘数据库里：

`ingest → synthesize（可选的教师扩写）→ render → mix → train → eval → gate → report`

- **数据版本**按内容寻址：相同的输入永远得到同一个版本 id，位于 `work/data/versions/` 下。
- **训练**走适配器：`mock` 用于离线演示，`sft` 用于 CUDA 或 Apple MPS 上的真实全参数 SFT，`command` 用于其他任何训练方式。
- **评测**用规则判分器、Python 判分器或 LLM 判分器给 heldout 打分。
- **门禁**把指标和阈值比较；门禁没通过也会写出报告，并以退出码 `3` 结束。
- **服务**：`distill-studio serve` 在 `127.0.0.1:8427` 托管 Studio API 和界面（见[评测看板](../assets/eval.png)）；`distill-studio gateway` 在 `127.0.0.1:8440` 把训练好的模型放在 OpenAI 兼容端点后面。

一切都放在项目目录里：`distill.yaml`、`domain/` 和 `work/`。见 [`docs/CONCEPTS.md`](../CONCEPTS.md)。

## Docker

单个镜像在同一源下同时提供 Studio API 和构建好的 Web 应用。本地构建并运行（GHCR 镜像尚未发布）：

```sh
docker compose -f docker/docker-compose.yml up --build
```

挂载目录、uid 10001 所有权和环境变量见 [`docker/README.md`](../../docker/README.md)。

## 适合谁

| 你是… | 从哪开始 |
| --- | --- |
| 刚接触蒸馏 | 上面的[快速开始](#快速开始) — toy 演示不需要 GPU、权重和 API key — 或 [Docker](#docker) |
| 使用智能体 harness | `distill-studio skills install --for codex\|claude\|workbuddy\|deepseek\|all` 或 `distill-studio mcp` — 见 [`docs/HARNESSES.md`](../HARNESSES.md) |
| 高级用户 | 从 Release 的 wheel 安装引擎（PyPI 发布后也可 `pip install distill-studio-server distill-studio-pipeline`），用 `@sparklumina/distill-studio/embed` 嵌入 Studio 界面，并阅读 [`docs/ADAPTERS.md`](../ADAPTERS.md) 和 [`docs/EXTENDING.md`](../EXTENDING.md) 的适配器契约 |

## 文档地图

| 文件 | 内容 |
| --- | --- |
| [`docs/zh/QUICKSTART.md`](QUICKSTART.md) | 五分钟 mock 版本：建项目、装引擎和 CLI、跑一次流水线、看报告、打开 Studio。 |
| [`docs/zh/TRAINING.md`](TRAINING.md) | 真实训练全流程：环境自检、下载权重、Mac 上用 MPS 训练、Linux 上用 CUDA 训练、vLLM 推理线、网关、评测 checkpoint、故障排查表。 |
| [`docs/zh/AGENT.md`](AGENT.md) | 把工作流交给编码智能体：`skills install`、`agent-setup`、MCP 配置、可用提示词、`verify-harness.sh` 自检。 |
| [`docs/QUICKSTART.md`](../QUICKSTART.md) | 英文快速开始（权威版本）。 |
| [`docs/TRAINING.md`](../TRAINING.md) | 英文完整训练指南。 |
| [`docs/CONCEPTS.md`](../CONCEPTS.md) | 项目、数据版本、run、门禁、报告。 |
| [`docs/CONFIG.md`](../CONFIG.md) | `distill.yaml` 的每个键、类型和默认值。 |
| [`docs/API.md`](../API.md) | Studio HTTP API、鉴权和错误信封。 |
| [`docs/DEPLOY.md`](../DEPLOY.md) | 长驻服务、Docker、CORS、升级。 |
| [`docs/FAQ.md`](../FAQ.md) | 按错误码查最短修法。 |
| [`docs/MCP.md`](../MCP.md)、[`docs/HARNESSES.md`](../HARNESSES.md) | 智能体接口。 |
| [`docs/ADAPTERS.md`](../ADAPTERS.md) | 训练、推理、判分和脚本契约。 |
| [`docs/EXTENDING.md`](../EXTENDING.md) | 写校验器、阶段 runner 和适配器插件，嵌入界面，REST API 和 CLI 信封。 |
| [`docs/CLOUD.md`](../CLOUD.md) | 教师模型、LLM 判分和云端评测目标。 |
| [`docs/RELEASE.md`](../RELEASE.md) | 发布流程、版本纪律和剩余的 registry 配置。 |
| [`docs/PRD.md`](../PRD.md) | 完整产品规格。 |
| [`docs/ROADMAP.md`](../ROADMAP.md) | 任务拆分和里程碑。 |
| [`CONTRIBUTING.md`](../../CONTRIBUTING.md)、[`AGENTS.md`](../../AGENTS.md) | 贡献者和智能体指南。 |

## 许可

MIT — 见 [`LICENSE`](../../LICENSE)。

欢迎贡献：先读 [`CONTRIBUTING.md`](../../CONTRIBUTING.md) 并运行其中列出的检查。

隐私与安全：默认本地优先，没有遥测，不内置 API key；provider 密钥从你指定的环境变量读取，网关密钥文件只留在你自己的机器上。

## 一句话约定

- 所有命令都接受 `--json`，在 stdout 上只打印一个信封：`{ok, exit_code, command, stage, error, artifacts, next, data}`。
- 退出码：`0` 成功，`1` 执行失败，`2` 配置或用法错误，`3` 门禁未通过，`4` 环境缺失。
- 项目就是任何一个含 `distill.yaml` 的目录；`work/` 保存数据版本、run、评测和报告。
- 不要把 `config/keys.json` 提交到版本库，也不要把真实密钥写进文档、截图或聊天里。
