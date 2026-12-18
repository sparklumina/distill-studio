# 接入编码智能体

完整指南见 [`docs/zh/AGENT-GUIDE.md`](AGENT-GUIDE.md)（英文版 [`docs/AGENT-GUIDE.md`](../AGENT-GUIDE.md)）：30 秒接入、4 条可复制提示词、各 harness 接法、智能体执行步骤、实测证据和自检。本页只做速查。

- **安装 CLI 和 Python 引擎**：见 [README 快速开始](README.md#快速开始) —— 一行 `scripts/install.sh`，或使用 v0.1.3 Release 资产，`npm install -g --prefix "$HOME/.local" …` 免 sudo。
- **安装 skill 或引导块**：`distill-studio skills install --for claude`（或 `codex | workbuddy | deepseek | all`；加 `--project` 只作用于当前目录）。
- **注册 MCP 服务**：`distill-studio mcp`，16 个 `ds_*` 工具；配置 JSON 见 [AGENT-GUIDE 第 3 节](AGENT-GUIDE.md#3-配置-harness)。
- **各 harness 的路径、幂等与排错表**：见 [`docs/HARNESSES.md`](../HARNESSES.md)；**工具参考**见 [`docs/MCP.md`](../MCP.md)。
- **自检**：`scripts/verify-harness.sh all --allow-skip`；真实会话用 `scripts/verify-harness-live.sh --live claude --mcp --model sonnet`。
