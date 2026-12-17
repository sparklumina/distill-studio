# Distill Studio 中文文档

[English](../../README.md) | **简体中文**

Distill Studio 是一个本地优先、面向智能体的蒸馏工作台：选一个小基座模型，带上你自己的数据，可选地用教师模型扩写和标注，在你自己的硬件上训练（也可以用 mock 适配器），用质量门禁评测，然后把结果放在 OpenAI 兼容网关后面提供服务。

这个目录是英文文档的中文镜像。命令、参数、字段名、错误码和配置键一律保持英文原样，所以照着做时可以直接复制；只有解释性文字翻译成中文。英文原文是权威版本，两边不一致时以英文为准。

## 按场景选择

| 场景 | 时间 | 从哪开始 |
| --- | --- | --- |
| **0. 先跑通** — mock 流水线，不需要 GPU，不需要权重 | 5–10 分钟 | [QUICKSTART.md](QUICKSTART.md) |
| **1. 在 Mac 上训练** — 在 Apple 芯片上用真实的 `sft` 适配器（MPS），慢，但是真的训练 | 约半天，主要花在下载上 | [TRAINING.md 场景 1](TRAINING.md#场景-1--没有-nvidia-gpu-的-mac慢但真实的训练) |
| **2. 在 Linux + NVIDIA 上训练并服务** — CUDA 上跑 SFT、起 vLLM 推理线、网关、评测刚训练出来的 checkpoint | 约半天 | [TRAINING.md 场景 2](TRAINING.md#场景-2--linux--nvidia-gpu训练服务评测) |
| **3. 接给编码智能体** — 安装 skill/AGENTS.md、配置 MCP、可直接用的提示词 | 10 分钟 | [AGENT.md](AGENT.md) 与 [TRAINING.md 场景 3](TRAINING.md#场景-3--接入你的编码智能体) |

场景 0 只需要 Node 18+ 和 Python 3.10+。场景 1 和场景 2 额外需要训练依赖、模型权重（最小的预设约 1.2–1.5 GB）和一次模型下载；每一步的命令、预期输出和错误码都写在 [TRAINING.md](TRAINING.md) 里。

## 文档地图

| 文件 | 内容 |
| --- | --- |
| [QUICKSTART.md](QUICKSTART.md) | 五分钟 mock 版本：建项目、装引擎和 CLI、跑一次流水线、看报告、打开 Studio。 |
| [TRAINING.md](TRAINING.md) | 真实训练全流程：环境自检、下载权重、Mac 上用 MPS 训练、Linux 上用 CUDA 训练、vLLM 推理线、网关、评测 checkpoint、故障排查表。 |
| [AGENT.md](AGENT.md) | 把工作流交给编码智能体：`skills install`、`agent-setup`、MCP 配置、可用提示词、`verify-harness.sh` 自检。 |

英文文档（本仓库的权威版本）：

- [`docs/QUICKSTART.md`](../QUICKSTART.md) — 第一次运行
- [`docs/TRAINING.md`](../TRAINING.md) — 三种场景的完整训练指南
- [`docs/CONCEPTS.md`](../CONCEPTS.md) — 项目、数据版本、run、门禁、报告
- [`docs/CONFIG.md`](../CONFIG.md) — `distill.yaml` 的每个键、类型和默认值
- [`docs/API.md`](../API.md) — Studio HTTP API、鉴权和错误信封
- [`docs/DEPLOY.md`](../DEPLOY.md) — 长驻服务、Docker、CORS、升级
- [`docs/FAQ.md`](../FAQ.md) — 按错误码查最短修法
- [`docs/MCP.md`](../MCP.md)、[`docs/HARNESSES.md`](../HARNESSES.md) — 智能体接口
- [`docs/ADAPTERS.md`](../ADAPTERS.md) — 训练、推理、判分和脚本契约

## 一句话约定

- 所有命令都接受 `--json`，在 stdout 上只打印一个信封：`{ok, exit_code, command, stage, error, artifacts, next, data}`。
- 退出码：`0` 成功，`1` 执行失败，`2` 配置或用法错误，`3` 门禁未通过，`4` 环境缺失。
- 项目就是任何一个含 `distill.yaml` 的目录；`work/` 保存数据版本、run、评测和报告。
- 不要把 `config/keys.json` 提交到版本库，也不要把真实密钥写进文档、截图或聊天里。
