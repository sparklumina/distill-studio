# 把 Distill Studio 交给你的编码智能体

这份指南写给通过编码智能体来使用工作台的人 —— Claude Code、Codex、WorkBuddy、DeepSeek，或者任何能执行 shell 命令的智能体。内容包括：最短接入方式、最常用的 4 条提示词、智能体在你的机器上实际会做什么、实测证据，以及如何自检。

各 harness 的安装路径、幂等规则和安装器故障排查表在 [`docs/HARNESSES.md`](../HARNESSES.md)；工具参考在 [`docs/MCP.md`](../MCP.md) 和 [`mcp/README.md`](../../mcp/README.md)。本文只做指引，不重复那些内容。

## 1. 30 秒版本

两条命令装好两半 —— Node CLI 和 Python 引擎；然后选一种智能体接入面，贴一条提示词。

```sh
# 1. 安装 CLI 和 Python 引擎（一行脚本；需要 Node.js 18+ 和 Python 3.10+）
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"
#    手动替代做法，从 v0.1.3 Release 资产安装：
#    pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
#    npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
#    export PATH="$HOME/.local/bin:$PATH"

# 2. 给智能体一种接入面
distill-studio skills install --for claude    # 或：codex | workbuddy | deepseek | all
# 或者注册 MCP 服务：distill-studio mcp
```

如果手动安装且还没下载 Release 资产，一条命令即可：`gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist`；完整安装步骤和离线说明见 [README 快速开始](README.md#快速开始)。

然后贴一条[第 4 节](#4-可直接复制的提示词)里的提示词。整个接入就这些：智能体读装好的 skill（或调用 `ds_*` MCP 工具），跑非交互 CLI，然后把结论和产物路径回报给你。

## 2. 为什么它对智能体友好

- **一套非交互 CLI。** 参数给全时 `distill-studio` 不会交互提问，每条命令都接受 `--json`，stdout 只输出一个信封：`{ok, exit_code, command, stage, error, artifacts, next, data}`。退出码稳定：`0` 成功，`1` 执行失败，`2` 配置或用法错误，`3` 门禁未通过，`4` 环境缺失。完整契约见 [`docs/EXTENDING.md`](../EXTENDING.md#cli-json-envelope-and-exit-codes)。
- **两种接入面，同一组命令。** `distill-studio skills install` 把 skill（`skills/distill-studio/SKILL.md`）或带标记的引导块写进 harness；`distill-studio mcp` 是 JSON-RPC 2.0 stdio 服务，把同一套工作流暴露成 16 个 `ds_*` 工具（project、config、doctor、data、synthesize、train、eval、gate、report、run、status、serve info、gateway action）。在仓库检出里工作的智能体以 [`AGENTS.md`](../../AGENTS.md) 为契约。
- **默认离线。** mock 流水线、脚手架、校验、报告和 Studio 都不需要网络、GPU、模型权重或 API key。只有配置要求 `sft` 适配器且权重已经放在磁盘上时，才会开始真实训练。
- **清晰的安全边界。** 工作台不会自己下载模型权重（`distill-studio models download-guide` 只打印命令），也不会在配置没有指定 provider、命令没有明确要求时发出任何云端请求（`synthesize` 需要 `--yes`，`providers check` 是一次显式调用）。provider 密钥只从 `api_key_env` 指定的环境变量读取，绝不写进配置、产物或日志。网关的 admin/infer 密钥在 `config/keys.json` 里；智能体不应该读取、打印或复制这个文件。云端契约见 [`docs/CLOUD.md`](../CLOUD.md)。

## 3. 配置 harness

### 安装智能体接入面

每个 harness 任选一种接入面；两种都用同一个安装器。`--project` 作用于当前目录而不是用户主目录；`--dry-run --json` 只显示将写入什么，不实际写入。重复运行只会替换安装器自己的受管块或 skill，没变化时返回 `unchanged`。

| Harness        | skill / 引导块命令                                                                                                  | 写入位置                                                                                                                | MCP                                                                 |
| -------------- | ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Claude Code    | `distill-studio skills install --for claude`（或加 `--project`）                                                    | `~/.claude/skills/distill-studio/SKILL.md` 和 `references/`；加 `--project` 时在 `<dir>/.claude/skills/distill-studio/` | `.mcp.json` 或 `--mcp-config`；工具名为 `mcp__distill-studio__ds_*` |
| Codex          | `distill-studio skills install --for codex`（或加 `--project`）                                                     | `~/.codex/AGENTS.md` 里的标记块；加 `--project` 时在 `<dir>/AGENTS.md`                                                  | 同样的 `mcpServers` JSON 写进该 harness 的 MCP 设置                 |
| WorkBuddy      | `distill-studio skills install --for workbuddy`（或加 `--project`）                                                 | `~/.workbuddy/skills/` 或 `~/.workbuddy/AGENTS.md` 里的标记块                                                           | 同样的 `mcpServers` JSON，放在该 harness 存放 stdio server 的位置   |
| DeepSeek       | `distill-studio skills install --for deepseek`（或加 `--project`）                                                  | `~/.deepseek/AGENTS.md`，标记 `distill-studio:deepseek`                                                                 | 同样的 `mcpServers` JSON                                            |
| 其他任意智能体 | `distill-studio skills install --for generic` 打印接线说明；见 [`harnesses/generic.md`](../../harnesses/generic.md) | 让智能体读 `skills/distill-studio/SKILL.md`                                                                             | 任意 stdio MCP 客户端                                               |

`distill-studio skills install --for all` 一次装好 codex、claude、workbuddy 和 deepseek。harness 目录不存在时会报 `manual` 并附手动步骤，命令仍以退出码 0 结束。精确的探测顺序、标记和幂等规则见 [`docs/HARNESSES.md`](../HARNESSES.md#common-steps)。

### 注册 MCP 服务

`distill-studio mcp` 对所有支持 stdio MCP 的 harness 都是同一份配置：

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

加上 `"env": {"DISTILL_STUDIO_PYTHON": "/path/to/python3"}` 可以钉住服务端工具调用要用的解释器 —— 和 CLI 读的是同一个变量。从仓库检出运行时，把 `command` 设为 `packages/cli/bin/distill-studio.js` 的绝对路径，`args` 保持 `["mcp"]`。Claude Code 也可以用：

```sh
claude mcp add distill-studio -e DISTILL_STUDIO_PYTHON=/path/to/python3 -- distill-studio mcp
```

启动服务时不要加多余参数，也不要动 stdout；stdout 只承载 JSON-RPC 帧。工具参考见 [`docs/MCP.md`](../MCP.md)。

## 4. 可直接复制的提示词

这些提示词让智能体自己选命令、自己读 `--json`。用 skill 或 MCP 都能用。

### 4.1 mock 闭环 —— 建项目、冻结、跑、出报告

```text
用 distill-studio 在 ./demo 建一个 toy-nlu 项目，把内置数据冻结成 "toy-nlu-v1"，
用 `distill-studio run --json` 端到端跑完 mock 流水线，告诉我门禁结论、通过率和报告
在哪里。读一下 REPORT.md 并给我总结。
```

预期：退出码 0，heldout 30 条命中 28 条（通过率 0.9333），门禁 1/1 通过，生成 `work/reports/<run-id>/REPORT.md` 和 `report.json`。

### 4.2 校验并修复配置

```text
用 distill-studio 校验 ./distill.yaml。如果无效，列出每个问题对应的 JSON 路径，
告诉我具体该改哪个字段、为什么；如果有效，运行 `distill-studio doctor --json`，
解释每个 warn 或 fail 项，并给出修复它的命令。
```

预期：配置里有错误枚举或未知预设时，`validate` 以退出码 2 结束并给出精确路径；`doctor --json` 把 `ok` / `warn` / `fail` 项分开，并附修复方式。

### 4.3 真实训练准备（先看下载指引，dry run，再训练）

```text
把 ./demo 切换成用 qwen3-0.6b 预设做真实训练。先运行 `distill-studio doctor --json`
和 `distill-studio models download-guide qwen3-0.6b`，把打印出来的下载命令和 [train]
附加依赖命令给我看 —— 不要自己下载权重，等我确认。把 distill.yaml 改成：
adapter sft，preset qwen3-0.6b，params { epochs: 1, max_len: 256, micro_batch: 1,
global_batch: 4, warmup_steps: 1 }。校验后运行 `distill-studio train --dry-run`，
然后停下来等我确认计划。我确认后再冻结 toy 数据，运行
`distill-studio run --adapter sft --json`；从 metrics.json 里报告步数、最终 loss 和
checkpoint 路径。
```

为什么要停一下：`qwen3-0.6b` 的权重需要下载约 1.2–1.5 GB，真实训练在你的硬件上要跑几分钟到几小时。智能体应该把准备做完后等你确认。完整流程（包括 Apple MPS 和 Linux + NVIDIA 两种路径）见 [`docs/zh/TRAINING.md`](TRAINING.md)。

### 4.4 云端教师合成与 LLM 判分（用你自己的 OpenAI 兼容端点）

```text
用我自己的 OpenAI 兼容端点给 ./demo 配好可选的云端辅助：在 models.providers[] 里加
一个名为 cloud_teacher 的条目，base_url 为 ${TEACHER_BASE_URL}，api_key_env 为
TEACHER_API_KEY，model 为 ${TEACHER_MODEL}，roles 为 [teacher, judge]；不要把密钥
本身写进任何地方。配置 synthesize 的 teacher 为 cloud_teacher，models.judge 的
provider 为 cloud_teacher、kind 为 llm。先运行 `distill-studio providers check --json`，
再运行 `distill-studio synthesize --dry-run --sample 2 --json`，在花任何钱之前把预估
调用数、token 数和预算是否够给我看。我确认之前不要运行 `synthesize --yes`。
```

密钥只在用到 provider 时从 `api_key_env` 指定的环境变量读取；配置里只存变量名。`synthesize --dry-run` 不发请求也不写文件；真正合成必须带 `--yes`。契约与校验器见 [`docs/CLOUD.md`](../CLOUD.md)。

## 5. 智能体执行的步骤

一次正常的会话大致是这样 —— 智能体自己跑这些命令，最后两项回报给你：

1. `distill-studio doctor --json` —— 检查 Python 3.10+、pipeline 包、Node、工作目录可写性、端口，以及（真实训练时）权重路径。退出码 `4` 加 `env_*` 错误说明唯一要修的是环境缺口。
2. 安装接入面：`distill-studio skills install --for <harness>`（或注册 MCP 服务）；也可以先跑 `distill-studio skills install --for all --dry-run --json` 看会写什么。
3. 新建或接管项目：`distill-studio init ./demo --template toy-nlu`（或 `create-distill-studio`），再 `distill-studio validate`。
4. 冻结数据：`distill-studio data freeze --name <name> --source template:toy-nlu`。
5. 运行：`distill-studio run --json` —— 八个阶段 `ingest → synthesize（可选）→ render → mix → train → eval → gate → report`。退出码 `0` 也可能带门禁 `fail` 结论（只有退出码 `3` 才表示门禁未通过）；退出码 `3` 仍会写出报告；`2` 表示配置或参数有错；`1` 表示某个阶段失败，信封里的 `error` 和 `stage` 会指出位置。
6. 报告：`distill-studio report`（或 `report --json`），读 `work/reports/<run-id>/REPORT.md` 和 `report.json` —— 门禁结论、实测值与阈值、失败样本和产物路径。
7. 可选：`distill-studio serve` 打开 `http://127.0.0.1:8427` 的 Studio 界面，或 `distill-studio gateway` 打开 `http://127.0.0.1:8440` 的 OpenAI 兼容推理端点。

每条命令都返回同一个 JSON 信封；`next` 字段告诉智能体自然的下一步。带预期输出的命令见 [`docs/zh/QUICKSTART.md`](QUICKSTART.md)。

## 6. 实测证据

真实的无头 Claude Code 会话记录在 [`docs/HARNESSES.md`](../HARNESSES.md#live-session-record--2026-12-17)（2026-12-17，macOS，Claude Code 2.1.332，本地 Anthropic 兼容网关，Python 3.11 虚拟环境）。注意那次记录里被测的包是 **0.0.1 预发布 tarball**，装在临时 prefix 里；0.1.x 版本的 CLI、skill 安装器和 MCP 接入面与之一致，下面的脚本可以直接针对你装的版本重跑检查。

- **结果：** 验证器打印 **25 行 PASS、0 FAIL**，`RESULT: PASS`。
- **会话 A（skill）：** 退出码 0，**16 轮**，14 次工具调用（`Skill`、`Bash`）；建出 `toy-nlu` 项目，数据版本 `v-935968af447639`，run `run-20261217-093402`，`verdict=pass`，**通过率 93.3%**（28/30，阈值 0.85），答案里给出了报告路径。同一会话之前两次运行分别用了 14 轮和 20 轮。
- **会话 B（MCP）：** 退出码 0，**19 轮**，17 次工具调用，其中包含 **7 个不同的 `mcp__distill-studio__ds_*` 工具**；同一数据版本，run `run-20261217-093433`，`verdict=pass`，93.3%；直接跑 `report --json` 交叉核对同样是退出码 0、`verdict=pass`。之前两次运行分别用了 17 轮和 15 轮，涉及 9 个和 7 个不同的 `ds_*` 工具。
- **Codex、WorkBuddy、DeepSeek：** 只做到脚本级验证。测试机上 Codex 和 WorkBuddy 有配置目录但没有 CLI 可执行文件，DeepSeek 不存在，所以这三个没有跑真实会话。`scripts/verify-harness.sh all --allow-skip` 覆盖了安装和 CLI 闭环：三个 harness 通过，`deepseek` 因未安装被跳过。真实会话等有对应 CLI 的环境再补。

同一份记录里有一条如实的说明：会话 B 第一次用网关默认模型时，MCP 服务显示 `connected`，但模型看不到任何 `mcp__*` 工具。换成 `--model sonnet` 后 16 个工具全部可见。工具是否可见取决于模型/网关，不是服务端缺陷；MCP 验证脚本遇到这种情况会直接失败，不会接受退回纯 CLI 的运行。

## 7. 自检与故障排查

### 自己跑检查

```sh
# 安装 + 幂等 + CLI 闭环，在一次性 HOME 和一次性项目里跑；不会写你的真实 harness 目录。
# 每个 harness 打印 PASS / FAIL / SKIP。
scripts/verify-harness.sh all --allow-skip

# 可选：真实的无头 Claude Code 会话（需要 claude CLI、Node，以及通过
# DISTILL_STUDIO_PYTHON 可达的、装有 pipeline 的 Python 3.10+）。
export DISTILL_STUDIO_PYTHON=/path/to/python-with-the-pipeline
scripts/verify-harness-live.sh --live claude --mcp --model sonnet \
  --evidence-dir /tmp/distill-studio-live --keep
```

`verify-harness.sh` 接受 `<codex|claude|workbuddy|deepseek|all>` 以及 `--project-dir`、`--keep`、`--allow-skip`、`--evidence-dir`。`verify-harness-live.sh` 不带 `--live` 时什么都不跑，目前只支持 `--live claude`，另接受 `--mcp`、`--timeout <秒>`、`--evidence-dir <目录>`、`--project-dir <目录>`、`--keep`、`--claude <路径>` 和 `--model <名称>`。两个脚本都在仓库检出的 `scripts/` 里。

### 常见问题

| 现象                                                      | 含义                                                                                          | 修复                                                                                                                            |
| --------------------------------------------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| MCP 服务显示 `connected`，但智能体看不到 `mcp__*` 工具    | 新版 Claude Code 会延迟加载 MCP schema，需要用 `ToolSearch` 载入；或者网关模型不转发 MCP 工具 | 先让智能体执行 `ToolSearch`，`select:ds_status,ds_run,ds_report,...`；还是没有就换模型（实测记录用的是 `--model sonnet`）       |
| 每次调用 `distill-studio` 都弹权限确认                    | harness 默认拦截 shell 命令                                                                   | 只对项目目录授权，不要全局授权；CLI 只写项目工作目录                                                                            |
| `distill-studio init .` 报 `target_not_empty`             | 项目级 skill 安装已经创建了 `.claude/`，目录非空                                              | 建到子目录：`distill-studio init ./demo --template toy-nlu`                                                                     |
| `doctor` 报 `python` 为 `fail`，或 `env_pipeline_missing` | CLI 找到的 Python 3.10+ 解释器里没有 pipeline 包                                              | 把 Release wheel 装进那个解释器，或用 `DISTILL_STUDIO_PYTHON`（以及 MCP 的 `env` 项）指向正确的 python                          |
| 安装器把所有目标都报 `manual`                             | 找不到 skill 来源（CLI 太旧或目录被复制过）                                                   | 从 Release 资产重装 `distill-studio`，在仓库检出里运行，或设置 `DISTILL_STUDIO_SOURCE`                                          |
| 智能体想打开 `config/keys.json`                           | 它在找网关或 provider 密钥                                                                    | 立刻阻止：provider 密钥只从 `distill.yaml` 指定的环境变量读取；网关密钥文件是留给你自己的服务调用的，智能体不应读取、打印或分享 |
| Windows 路径或 MCP 看不到项目                             | 配在 Windows 侧的 MCP 服务看不到 WSL 路径                                                     | 在 WSL2 里运行 harness 和 CLI；`distill.yaml` 用正斜杠                                                                          |

完整的安装器与 harness 故障排查表见 [`docs/HARNESSES.md`](../HARNESSES.md#troubleshooting)，按错误码查修法见 [`docs/FAQ.md`](../FAQ.md)，环境检查用 `distill-studio doctor --json`。
