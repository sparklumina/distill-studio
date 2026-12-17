# 接入编码智能体

[English](../HARNESSES.md) | **简体中文** | [返回索引](README.md)

Distill Studio 本来就是给智能体驱动的：每条 CLI 命令都接受 `--json` 并在 stdout 上只打印一个信封，MCP 服务把同一套命令暴露成 16 个 `ds_*` 工具，`skills install` 把一份引导块或 skill 写进 harness 配置。这一页是中文摘要；逐 harness 的路径、幂等规则和 WSL 注意事项以英文 [`docs/HARNESSES.md`](../HARNESSES.md) 为准。

## 两步准备

```sh
# 1. 安装 CLI（二选一）
npm install -g ./dist/distill-studio-0.1.0.tgz      # Release 资产；发布到 npm 后可用 distill-studio
node packages/cli/bin/distill-studio.js --version   # 仓库检出里

# 2. 让 CLI 指向装有 pipeline 的 Python 3.10+
export DISTILL_STUDIO_PYTHON=/path/to/python3
# Release 资产：pip install ./dist/distill_studio_pipeline-0.1.0-py3-none-any.whl ./dist/distill_studio_server-0.1.0-py3-none-any.whl
# 或仓库检出：pip install -e ./packages/pipeline -e ./packages/server
distill-studio doctor --json
```

安装器按顺序找 `skills/distill-studio/` 和 `harnesses/`：`DISTILL_STUDIO_SOURCE`、已安装的 npm 包（两棵目录都打包在内）、包含该包的仓库检出、从当前目录向上查找。都找不到时它把每个目标报告为 `manual` 并给出手工步骤，不会失败。

## 安装 skill 或引导块

```sh
distill-studio skills install --for claude              # 用户级
distill-studio skills install --for claude --project    # 写进当前项目
distill-studio skills install --for codex
distill-studio skills install --for workbuddy
distill-studio skills install --for deepseek
distill-studio skills install --for all
distill-studio skills install --for all --dry-run --json
distill-studio agent-setup --for all
```

| harness   | 写到哪里                                                                                                     | 备注                                                                                                                                  |
| --------- | ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| Claude    | `~/.claude/skills/distill-studio/SKILL.md` + `references/*.md`；`--project` 时在 `<project>/.claude/skills/` | 安装副本带 `distill-studio:managed` 标记，后续可以刷新；没有标记的同名文件属于别人，目标报 `manual`，什么都不写。                     |
| Codex     | `~/.codex/AGENTS.md`；`--project` 时是项目的 `AGENTS.md`                                                     | 块由 `<!-- distill-studio:begin -->` 和 `<!-- distill-studio:end -->` 界定；`~/.codex` 不存在时是 `manual`。                          |
| WorkBuddy | `~/.workbuddy/skills/`，或 `~/.workbuddy/AGENTS.md` 里的标记块                                               | 标记是 `distill-studio:workbuddy`，可以和其他 harness 共用一个 `AGENTS.md`。                                                          |
| DeepSeek  | `~/.deepseek/AGENTS.md`                                                                                      | 标记是 `distill-studio:deepseek`；目录不存在时 `manual`，提示也建议把 `skills/distill-studio/SKILL.md` 直接作为工具描述交给 harness。 |

通用选项：

| 选项              | 含义                                                                                                               |
| ----------------- | ------------------------------------------------------------------------------------------------------------------ |
| `--for <harness>` | `codex`、`claude`、`workbuddy`、`deepseek`、`all`，或 `generic`（仅 `skills install`）。                           |
| `--project`       | 装进当前项目而不是用户主目录。                                                                                     |
| `--dry-run`       | 打印路径和计划动作，不写文件。                                                                                     |
| `--json`          | 打印 `{ok, harness, targets:[{path, action, dry_run}]}`，`action` 是 `create`、`update`、`unchanged` 或 `manual`。 |

重跑只替换标记块或受管的 skill，没有变化时报告 `unchanged`；永远不会覆盖别人写的文件。

## 注册 MCP 服务

`distill-studio mcp` 是 stdio 上的 JSON-RPC 2.0 服务，16 个 `ds_*` 工具覆盖项目、配置、doctor、数据、合成、训练、评测、门禁、报告、run、状态、serve 信息和网关操作。所有支持 stdio MCP 的 harness 都用同一个入口：

```json
{
  "mcpServers": {
    "distill-studio": {
      "command": "distill-studio",
      "args": ["mcp"],
      "env": { "DISTILL_STUDIO_PYTHON": "/path/to/python3" }
    }
  }
}
```

Claude Code 还可以从 shell 注册：

```sh
claude mcp add distill-studio -e DISTILL_STUDIO_PYTHON=/path/to/python3 -- distill-studio mcp
```

从仓库检出运行时，把 `command` 换成 `packages/cli/bin/distill-studio.js` 的绝对路径，`args` 仍为 `["mcp"]`。启动时不要带其他参数，也不要动 stdout：它只承载协议帧，诊断信息走 stderr。工具字段和统一信封见 [`docs/MCP.md`](../MCP.md) 与 `mcp/README.md`。

## 能用的提示词

```text
Using distill-studio, create a toy-nlu project in ./demo, run the mock pipeline
end to end, and tell me the gate verdict and where the report is.
```

```text
Run `distill-studio doctor --json` in this project and explain every warn or
fail item, with the exact command that fixes it.
```

```text
Switch ./demo to real training: adapter sft, preset qwen3-0.6b, one epoch,
max_len 256, micro batch 1, global batch 4, warmup 1. Download guide first,
validate, freeze the toy data, run the train stage, and report steps, final
loss and the checkpoint path from metrics.json.
```

```text
Start the inference gateway for this project, check /health and /v1/models,
then send one chat completion to the `local` line with the infer key from
config/keys.json and show me the response and the meta block. Never print the
key.
```

```text
Re-run evaluation for run <run-id> from eval to report with eval.target: line,
then summarise each gate: status, measured value, threshold and the reason.
```

这些提示词都假定智能体能自己选命令、自己解析 `--json`。真实训练需要 `[train]` 附加依赖和权重，完整步骤见 [TRAINING.md](TRAINING.md)。

## 自检

```sh
scripts/verify-harness.sh all --allow-skip
```

对每个选中的 harness，脚本会：

1. 检测 harness（`PATH` 上的 CLI 或它的配置目录）；
2. 装进一次性 `HOME` 并校验写入内容；
3. 重复安装一次，证明幂等；
4. 在一次性项目里跑 CLI 闭环：`doctor --json` → `init` → `data freeze --source template:toy-nlu` → `run --from render --to report` → `report --json`；
5. 把每个 JSON 载荷、报告副本和 `summary.txt` 留在证据目录（默认 `/tmp/distill-studio-verify/`，可用 `--evidence-dir` 或 `DISTILL_STUDIO_VERIFY_DIR` 改）。

输出行是 `PASS`、`FAIL` 或 `SKIP`（harness 缺失时附 `未安装：<missing>` 和手工步骤）。至少一个 harness 通过时退出 0；全部跳过但给了 `--allow-skip` 时也退出 0；否则退出 1（用法错误 2）。脚本从不写你真实的 harness 目录。

## 常见问题

| 现象                                          | 原因                                             | 修法                                                                                                                                                                    |
| --------------------------------------------- | ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `doctor` 的 `python` 是 `fail`                | `PATH` 上没有 Python 3.10+。                     | 装 Python，或设 `DISTILL_STUDIO_PYTHON`。                                                                                                                               |
| `env_pipeline_missing`                        | Python 可用，但没装 pipeline。                   | 装 Release 的 wheel（`./dist/distill_studio_pipeline-*.whl`），或发布到 PyPI 后 `python3 -m pip install distill-studio-pipeline`（检出里用 `-e ./packages/pipeline`）。 |
| `serve`/`gateway` 报 `env_server_missing`     | server 包不可导入。                              | 装 Release 的 wheel（`./dist/distill_studio_server-*.whl`），或发布到 PyPI 后 `python3 -m pip install distill-studio-server`。                                          |
| 安装到处报 `manual`                           | 没找到 skill 源（旧 CLI，或拷来的目录树）。      | 重装 `distill-studio`、在检出里运行，或设 `DISTILL_STUDIO_SOURCE`。                                                                                                     |
| 安装器拒绝已存在的 skill                      | 那个文件不是 Distill Studio 写的。               | 手工合并，或用 `--project` 装到别处。                                                                                                                                   |
| `ds_gateway_action` 返回 `studio_unreachable` | Studio API 没运行。                              | `distill-studio serve` 后重试。                                                                                                                                         |
| MCP 客户端看不到工具                          | 服务启动时带了额外参数，或 stdout 被包装器吃掉。 | 不带参数启动 `distill-studio mcp`，别碰 stdout。                                                                                                                        |
| Windows / WSL                                 | 路径和解释器不在同一侧。                         | 在 WSL2 里装 Node 和 Python，`DISTILL_STUDIO_PYTHON` 指向 Linux 解释器，MCP 也在 WSL 里配置。                                                                           |

权限提示：智能体执行 `distill-studio` 可能需要授权，按项目目录授予即可；CLI 只写项目的 work root。完整表格见 [`docs/HARNESSES.md`](../HARNESSES.md)。
