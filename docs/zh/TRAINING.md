# 在自己的机器上训练 — 三个场景

[English](../TRAINING.md) | **简体中文** | [返回索引](README.md)

这是一份给第一次使用者的分步指南：不满足于 mock 演示，而是想真正做点事 — 在 Mac 上训练一个小模型，在带 NVIDIA GPU 的 Linux 上训练并服务，并把整套流程交给编码智能体。

[QUICKSTART.md](QUICKSTART.md) 仍然是五分钟的 mock 版本。这一页是长版本：安装、环境自检、模型权重、真实的 `sft` 训练、推理网关、评测刚训练出来的 checkpoint，以及智能体集成。下面每条命令都对照过本版本的 CLI 和引擎实际行为，每一步都说明了"做对了应该看到什么"。

## 本版本能做到什么

v0.1.3 里两条路径都能端到端跑通：mock 路径只需要 Node 和 Python，真实训练路径在装好 `[train]` 附加依赖、备好 checkpoint 之后即可使用。

| 环节                            | 本版本的行为                                                                                                                                                   | 你需要什么                                       |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| 通过 CLI 跑 `run --adapter sft` | 完成训练、写出 checkpoint 和 `metrics.json`、把 run 记录为 `succeeded`，并以退出码 0 打印一个 JSON 信封。训练器的逐步日志走 stderr，不会混进信封。             | `[train]` 附加依赖和模型权重 — 见 1.2。          |
| `eval.target: line`             | 把每条 heldout 提示发到正在运行的网关 `/v1/chat/completions`，使用第一个配置的推理线和 `inference.keys_path` 里的第一个 `infer` 密钥。                         | 网关在运行、密钥文件存在 — 见场景 2。            |
| `eval.target: local`            | 在进程内用 `transformers` 加载本次 run 的 checkpoint（`work/runs/<run-id>/ckpt`；run 没有 checkpoint 时用 `training.base_model`），不需要网关，也不需要 vLLM。 | `[train]` 附加依赖和真实 checkpoint — 见场景 1。 |

其余部分都是本版本的行为：`[train]` 附加依赖会装 `accelerate`，`doctor` 能通过 MPS 识别 Apple GPU，`sft` 适配器把 `metrics.json` 写进 train stage 读取的 run 目录（并在 `ckpt/` 里留一份副本）。

目标跑不起来时，原因是结构化的 `target_unavailable` 错误（缺 `torch`/`transformers` 或缺密钥文件为退出码 4；配置指向的不是真实权重为退出码 2），并带有说明修法的 hint — 见文末排障表。

## 场景 0 — 准备机器，看清全貌

只需要做一次。大约十分钟，另加下载时间；它能在你花时间下载权重之前先证明工具链是通的。

### 0.1 前置条件

- **Node.js 18 或更高** — `node --version`。CI 用 22。
- **Python 3.10 或更高** — `python3 --version`。pipeline、server 和训练都跑在这个解释器里。

如果 Python 不在 `PATH` 上，或者你把它放在虚拟环境里，先让 CLI 指向它：

```sh
export DISTILL_STUDIO_PYTHON=/path/to/venv/bin/python
```

`distill-studio doctor` 会报告它选中的解释器，选错了立刻就能看到。

### 0.2 安装 Python 引擎

在包发布到 PyPI 之前，从 GitHub Release 附带的两个 wheel 安装（见仓库 README 的快速开始）：

```sh
gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist
python3 -m pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
```

发布到 PyPI 之后，`python3 -m pip install distill-studio-server distill-studio-pipeline` 是等价命令；从仓库检出开发的贡献者可以用 `pip install -e ./packages/server -e ./packages/pipeline` 以可编辑方式安装。

这是能跑 mock 的引擎。真实训练还需要训练附加依赖（`[train]`），它会拉入 `torch`、`transformers`、`trl` 和 `peft`：

```sh
python3 -m pip install 'distill-studio-pipeline[train]'
# 用下载好的 wheel 时：
#   python3 -m pip install --find-links ./dist 'distill-studio-pipeline[train]'
```

两条命令用同一个解释器，如果你设置了 `DISTILL_STUDIO_PYTHON`，就用它指定的那个。在 Apple 芯片上，同一个附加依赖装的就是支持 MPS 的 `torch` 构建，不需要额外配置。

### 0.3 安装 CLI 和 Studio 界面

从同一批 Release 资产安装（当前可用）：

```sh
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"
# 发布到 npm 之后等价于：
#   npm install -g distill-studio @sparklumina/distill-studio
```

`--prefix "$HOME/.local"` 把两个 npm 包装在用户主目录下，不需要管理员权限；如果 npm 全局目录本来就对当前用户可写，直接 `npm install -g` 也可以，系统级安装则用 `sudo npm install -g`。安装时会从 npm registry 下载这些包声明的依赖（`yaml`；`react`、`react-dom`、`react-router-dom`）一次。

`distill-studio` 是 CLI；`@sparklumina/distill-studio` 是 Studio web 应用。两个都装，`distill-studio serve` 就能自动托管界面。没有 web 包时，`serve` 仍然启动 API，`/` 返回一段 JSON 提示，说明安装命令。

**从源码检出安装？** 把两个 npm 包打包成 tarball 再安装；发布产物也是这样打出来的，发布彩排用的也是它：

```sh
npm ci
npm run build
npm pack --workspace packages/cli --pack-destination .
npm pack --workspace packages/web --pack-destination .
npm install -g --prefix "$HOME/.local" ./distill-studio-<version>.tgz ./sparklumina-distill-studio-<version>.tgz
export PATH="$HOME/.local/bin:$PATH"
```

确认安装：

```sh
distill-studio --version
```

退出码 0，并打印一个版本号。npm 包、Python 发行包和容器镜像始终共享这个版本号 — 见 `docs/RELEASE.md`。

### 0.4 创建项目

从 Release 资产创建（当前可用）：

```sh
npx ./dist/create-distill-studio-0.1.3.tgz demo --template toy-nlu
cd demo
```

发布到 npm 之后，`npx create-distill-studio demo --template toy-nlu` 与之等价。生成器是离线的：它复制一个自包含项目（`distill.yaml`、`domain/` 领域包、README、`.gitignore`），不安装任何东西。

在仓库检出内部，也可以完全绕过 npm：

```sh
node packages/cli/bin/distill-studio.js init demo --template toy-nlu
```

预期：`Initialized .../demo/distill.yaml (project demo)` 和三行 `next:`。模板有 `toy-nlu`、`structured-extract`、`chat-assistant` 和 `minimal`。

### 0.5 先跑 mock 流水线（一分钟）

在碰权重之前，先证明这台机器上的配置、数据、评测和门禁都是通的：

```sh
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run
distill-studio report
```

应该看到：

- `validate` → 退出码 0，`Configuration is valid: <path>`。
- `data freeze` → `data version v-935968af447639 (toy-v1)`、`counts: train=60 heldout=30 corpus=90`、`guards: pass=6 warn=0 fail=0`。
- `run` → 退出码 0，`verdict pass`，门禁 `pass_rate: pass (93.3% vs >= 0.85)`。
- `report` → 写出 `work/reports/<run-id>/REPORT.md` 和 `report.json`。

退出码 3 表示 run 跑完了但有门禁没通过；退出码 2 是配置或用法错误；退出码 4 是环境缺失。每条命令都接受 `--json`，并且只打印一个信封。

### 0.6 逐项读 `distill-studio doctor --json`

```sh
distill-studio doctor --json
```

退出码 0 表示没有任何一项是 `fail`。在演示机器上 `warn` 是正常的。信封里的 `data.items` 是一个数组，逐行阅读。

| 项                 | `ok` 的含义                                           | `warn` / `fail` 的含义                            | 怎么做                                                                                                                                              |
| ------------------ | ----------------------------------------------------- | ------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `node`             | Node.js 18 或更高                                     | `fail`：低于 18                                   | 装 Node 18+（CI 用 22）。                                                                                                                           |
| `python`           | 找到了可用的 Python 3.10+                             | `fail`：没找到，或 `DISTILL_STUDIO_PYTHON` 不可用 | 装 Python 3.10+，或 `export DISTILL_STUDIO_PYTHON`。                                                                                                |
| `pipeline_package` | 该解释器能导入 `distill_studio_pipeline`              | `fail`：该解释器里没有这个包                      | `python3 -m pip install distill-studio-pipeline`（或 Release 的 wheel `./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl`），装进同一个解释器。 |
| `gpu`              | 找到了可用的加速器：NVIDIA 或 Apple MPS               | `warn`：该解释器找不到可用加速器                  | 见下面三种情况。                                                                                                                                    |
| `disk`             | work root 可写且有剩余空间                            | `warn`：剩余不足 1 GiB；`fail`：不可写            | 腾空间或修 `paths.work_root`。                                                                                                                      |
| `ports`            | `service.port`（8427）和 `inference.port`（8440）空闲 | `warn`：某个被占用；`skip`：不支持探测            | 停掉那个进程，或在 `distill.yaml` 里改端口。                                                                                                        |
| `model_weights`    | `paths.models_dir/<training.preset>` 存在             | `warn`：权重缺失；`skip`：没设 preset             | `distill-studio models download-guide <preset>`，再执行它打印的命令。                                                                               |
| `vllm`             | 同一个解释器里 `import vllm` 成功                     | `warn`：没装 vLLM                                 | 只有 `mode: vllm` 的推理线需要：`python3 -m pip install vllm`。                                                                                     |

`warn` 只是提示：mock 演示在 `gpu`、`model_weights`、`vllm` 都 warn 的情况下照样通过。只有 `fail` 才会让退出码变成 4。

#### GPU 的三种情况

1. **检测到 NVIDIA 显卡**（`gpu: ok`，detail 以 `NVIDIA GPU:` 开头，带显卡名称和总显存）。走场景 2。注意 detail 给的是总显存；下面的配方故意从小开始。
2. **Apple 芯片，没有 NVIDIA**（`gpu: ok`）。`doctor` 会问它选中的那个解释器 Metal 是否可用，并报告 `Apple GPU (MPS): real training available (slow)`。走场景 1。如果那个解释器里还没装 `torch`，这一项会变成 `gpu: warn`，detail 是 `Apple GPU (MPS) is present but torch is not installed` 并给出安装提示：先装 `[train]` 附加依赖再跑一次。也可以随时手工确认：

   ```sh
   python3 -c "import torch; print(torch.backends.mps.is_available())"
   ```

3. **完全没有 GPU**（`gpu: warn`：`No NVIDIA GPU detected; mock training is available for demos and CI`）。用 CPU 训练是可能的，但对真实模型没有实际意义。继续用 `adapter: mock`（演示、数据质量、门禁），或者用 `adapter: command` 驱动你已经在别处运行的训练器，或者把项目搬到有 GPU 的机器上。项目目录和 `distill.yaml` 是可移植的。

## 场景 1 — 没有 NVIDIA GPU 的 Mac（慢，但真实的训练）

目标：在 Apple 芯片上跑一次真实的 `sft`，产出 checkpoint 和 `metrics.json`。0.6B 模型要按分钟计，而不是秒；把结果当作整条路径的冒烟测试，而不是质量结论。

### 1.1 安装训练栈

```sh
python3 -m pip install 'distill-studio-pipeline[train]'
```

这个附加依赖里的 `torch` 在 Apple 芯片上就是 MPS 构建。只要 MPS 可用就会被自动选中，没有开关配置项。附加依赖也会装 `accelerate`，`transformers.Trainer` 需要它；如果在更早的版本上（没装 `accelerate`）跑，run 会停在 `Using the Trainer with PyTorch requires accelerate`，`python3 -m pip install 'accelerate>=1.1.0'` 可以解决。

### 1.2 下载基座权重

让 CLI 告诉你预设对应的命令，别猜路径：

```sh
distill-studio models download-guide qwen3-0.6b
```

它会打印三条可互换的命令，以及目标目录是否已经就绪：

```text
preset: qwen3-0.6b
models_dir: ./work/models (not present)
hf: huggingface-cli download Qwen/Qwen3-0.6B --local-dir ./work/models/qwen3-0.6b
modelscope: modelscope download --model Qwen/Qwen3-0.6B --local_dir ./work/models/qwen3-0.6b
mirror: HF_ENDPOINT=https://hf-mirror.com huggingface-cli download Qwen/Qwen3-0.6B --local-dir ./work/models/qwen3-0.6b
```

只选一条：

- **Hugging Face**（`huggingface-cli`）：默认路线，需要 `huggingface_hub` 的 CLI 和网络。
- **ModelScope**（`modelscope`）：`python3 -m pip install modelscope`，在 ModelScope 更快或被允许的地方使用。
- **hf-mirror**（`HF_ENDPOINT=...` 那条）：同一条命令换端点，用于 huggingface.co 很慢的网络。

**在项目目录里**执行，这样相对的 `./work/models` 会落在项目内。`qwen3-0.6b` 大约 1.2–1.5 GB — 一个 0.6B 模型的 `safetensors` 加 tokenizer 文件。

本版本没有 `models pull` 命令：`distill-studio models` 只有 `list` 和 `download-guide`，下载是有意留给打印出来的命令去做的。下载完再跑一次 `download-guide`，目录存在后 `(not present)` 会变成 `(present)`。

权重必须放在哪里：

- **默认位置**：`paths.models_dir/<training.preset>`，在 toy 项目里就是 `./work/models/qwen3-0.6b`。
- **其他地方**：把 `training.base_model` 设成那个路径。除非你总是从项目目录启动 CLI，否则请用**绝对路径**：这个值会原样交给训练器，相对路径是按进程的工作目录解析的，而不是按 `distill.yaml` 所在目录。

`doctor` 检查的正是这个路径，缺失时会 warn。

### 1.3 把项目切到真实训练

编辑项目根目录的 `distill.yaml`。其余保持不动，只改 `training` 块；toy 模板的完整替换如下：

```yaml
training:
  adapter: sft
  preset: qwen3-0.6b
  params: { epochs: 1, max_len: 256, micro_batch: 1, global_batch: 4, warmup_steps: 1 }
```

每一行的作用：

- `adapter: sft` — 用真实的全参数训练器替换 mock。
- `preset: qwen3-0.6b` — 选择小基座模型和它的默认配方（配方被下一行覆盖）。
- `epochs: 1` — 60 行数据过一遍，足以证明训练循环。
- `max_len: 256` — 短序列，压低显存和时间。
- `micro_batch: 1` 配 `global_batch: 4` — 每步一条序列，梯度累积四次，小机器上的有效 batch 为四。
- `warmup_steps: 1` — 只做一步学习率预热；默认的 20 会超过整个 run。

如果权重不在 `./work/models/qwen3-0.6b`，在 `training` 下加 `base_model:` 指向它。优先用绝对路径 — 训练器拿到的是原样的值，相对路径按你 shell 的工作目录解析。

先校验 — 一秒内就能抓出错误的枚举值或未知预设：

```sh
distill-studio validate
```

想只看计划不训练，用 dry run；它打印适配器、预设、数据集和样本数，不写任何文件：

```sh
distill-studio train --dry-run
```

### 1.4 冻结数据并开跑

```sh
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --adapter sft
```

冻结用的就是 mock 演示那份：`template:toy-nlu` 读取随安装包一起分发的 seeds 和 heldout。其他可接受的形式是 `dir:<path>`、`file:<path>` 和 `synth:<run>`；只写一个 id（比如 `toy-nlu`）是用法错误。

`--adapter sft` 只对这一次 run 覆盖 `training.adapter`，失败的实验不需要你来回改文件。

训练会跑完、写出 checkpoint，并把 run 记录为 `succeeded`、`verdict: pass`，命令以退出码 0 打印它惯常的单个 JSON 信封。`transformers` 仍会打印每步的 metrics 字典和 `train_runtime` 汇总，训练器的进度条也照常运行；这些输出都走 stderr，也就是人类可读摘要所在的位置。想要 stdout 上的信封时加 `--json`。

run 目录里留下的内容（见 1.5）：每个 stage 都记录为 `succeeded`，`metrics.json` 在 run 目录里，`REPORT.md` 也已写出。

这个配方在 Apple 芯片上的预期数字：60 行、`max_len` 256、micro batch 1、global batch 4 → 约 15 个优化步；`qwen3-0.6b` 大约 1–3 分钟训练时间，主要花在模型加载和第一步上。这样的设置下内存停留在个位数 GB。开始前**至少留 5 GB 可用磁盘**：权重（1.2–1.5 GB）、同样大小的 checkpoint 副本，再加日志。

### 1.5 读结果

看 run 目录：

```sh
ls work/runs/
```

每个 run 都有 `work/runs/<run-id>/`，里面有 `ckpt/`、`dataset.jsonl`、`manifest.json`、`metrics.json`、`params.json`、`logs/`、`state.json` 和 `train.log`。train stage 读的是 `work/runs/<run-id>/metrics.json`；checkpoint 里还留了一份字节相同的副本 `ckpt/metrics.json`，供单独运行 `train_sft.sh` 时使用。读哪份都行：

```sh
python3 -m json.tool work/runs/<run-id>/metrics.json
```

重要的键：

| 键                    | 预期                 | 含义                                                                                                    |
| --------------------- | -------------------- | ------------------------------------------------------------------------------------------------------- |
| `status`              | `"ok"`               | 适配器正常结束。                                                                                        |
| `adapter`             | `"sft"`              | 用哪个适配器训练的；演示 run 是 `"mock"`。                                                              |
| `device`              | `"mps"`（Apple GPU） | torch 实际用的设备：`cuda`、`mps`，两者都不可用时是 `cpu`。没带 Metal 支持的 torch 构建会打印 `"cpu"`。 |
| `steps`               | > 0，例如 15         | 优化步数。                                                                                              |
| `loss` / `final_loss` | 有限值，缓慢下降     | loss 曲线；60 行上的短训变化很小。                                                                      |
| `train_tokens`        | 几千                 | 数据过一遍的 token 数。                                                                                 |
| `duration_s`          | 数秒到数分钟         | 训练循环的墙上时间。                                                                                    |
| `peak_mem_gb`         | MPS 上很小且 > 0     | 设备内存。CUDA 给的是真实峰值；MPS 给的是 run 结束时的已分配量，当作下限看。                            |

checkpoint 在 `work/runs/<run-id>/ckpt/`，包含 `config.json`、`model.safetensors`、tokenizer 文件和 `training_args.bin`。这个目录就是一个完整模型：`transformers` 能加载，vLLM 能服务。

**恢复：重放 run 的尾部。** 不需要复制任何文件 — metrics 已经在流水线期望的位置。只重放训练之后的阶段：

```sh
distill-studio run --run-id <run-id> --from eval --to report
```

预期：退出码 0，列出每个阶段，`gate pass_rate: pass`，并写出带结论的 `work/reports/<run-id>/REPORT.md`（那次退出码 1 的 run 已经写过它，重放会刷新）。再跑 `distill-studio status` 会列出同一个 run。

**一次跑完的替代方案。** 用 `command` 适配器把同一个参考训练器作为子进程运行，它的输出会进 run 日志而不是 stdout：

```yaml
training:
  adapter: command
  preset: qwen3-0.6b
  base_model: /absolute/path/to/models/qwen3-0.6b
  command: ['python3', '-m', 'distill_studio_pipeline.scripts.train_sft']
  params: { epochs: 1, max_len: 256, micro_batch: 1, global_batch: 4, warmup_steps: 1 }
```

这样 `distill-studio run` 会正常结束并给出 `verdict pass`，run 级 `metrics.json` 直接存在，不需要复制。这里的 `base_model` 必须是绝对路径：适配器在 run 目录里执行命令。如果 `python3` 不是装了 `torch` 的那个，把 `DISTILL_STUDIO_PYTHON` 指定的解释器写进数组第一个元素。

### 1.6 在 Studio 里看

```sh
distill-studio serve
```

打开 <http://127.0.0.1:8427>。训练页列出 run、它的阶段、loss 曲线、日志和产物；成功的 run 在阶段列表里 `train` 是绿色。`service.host` 和 `service.port` 改地址，`--port` 可以不改文件直接覆盖端口。

## 场景 2 — Linux + NVIDIA GPU：训练、服务、评测

这是生产形态的路径：CUDA 上的真实 SFT、由 vLLM 服务的推理线、前面的网关，以及对刚产出的 checkpoint 的评测。

### 2.1 确认 GPU，然后选定一张卡

```sh
nvidia-smi
```

看驱动、CUDA 版本，以及哪些卡是真正空闲的。然后把整个会话固定到一张卡上 — 训练，以及稍后的 vLLM worker：

```sh
export CUDA_VISIBLE_DEVICES=0
```

设了之后，选中的卡在进程内就是索引 0，所以 `inference.lines[].gpu: 0` 指的就是它。这也能让 run 避开别人正在用的卡。

### 2.2 安装引擎和训练附加依赖

引擎从 Release 的 wheel 安装（见 0.2），发布到 PyPI 之后也可以跑 `python3 -m pip install distill-studio-server distill-studio-pipeline`，然后再装训练附加依赖：

```sh
python3 -m pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
# 训练附加依赖从已下载的 wheel 安装（发布到 PyPI 后：pip install 'distill-studio-pipeline[train]'）
python3 -m pip install --find-links ./dist 'distill-studio-pipeline[train]'
```

用虚拟环境（`python3 -m venv .venv && . .venv/bin/activate`）或专用环境；CUDA 版 `torch` 很大，不要混进系统 Python。

如果 run 报 `Using the Trainer with PyTorch requires accelerate>=1.1.0`，说明你的 `transformers` 比附加依赖里的 `accelerate` 新：在同一个环境里执行 `python3 -m pip install 'accelerate>=1.1.0'`。

### 2.3 下载权重

```sh
distill-studio models download-guide qwen3-0.6b
```

在项目目录里执行打印出的三条命令之一。在共享机器上，优先选一个容量够放权重加一份 checkpoint 副本的数据盘，并把 `training.base_model` 设成那个绝对路径，而不是依赖 `./work/models`。

用 `distill-studio doctor --json` 的 `model_weights` 项确认：应该是 `ok` 并指出目录。

### 2.4 配置并训练

和场景 1 一样的 `training` 块，只改一处 — 预设配方会约束内存，但第一次真实训练仍然从一轮开始：

```yaml
training:
  adapter: sft
  preset: qwen3-0.6b
  params: { epochs: 1, max_len: 512, micro_batch: 2, global_batch: 8, warmup_steps: 2 }
```

`global_batch` 必须能被 `micro_batch` 整除 — 训练器会累积 `global_batch / micro_batch` 个 micro step。逐步调大 `micro_batch` 直到内存舒服为止，然后就停；不要为了填满显卡而继续加。

```sh
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --adapter sft
```

`run --adapter sft` 在 CUDA 上和 1.4 完全一致：训练跑完、checkpoint 和 `metrics.json` 完整、run 记录为 `succeeded`，命令以退出码 0 打印一个 JSON 信封，训练器的步进日志走 stderr。如果想在训练器前面套自己的启动器，可以用 1.5 的 `command` 适配器块。下游的一切（网关、评测、Studio）只需要 checkpoint 目录，所以场景的其余部分不受影响。

一张现代显卡上 60 行数据预计几十秒到两分钟。用 `python3 -m json.tool work/runs/<run-id>/metrics.json` 读 metrics（checkpoint 里 `ckpt/metrics.json` 还有一份副本）：

| 键                    | CUDA 上的预期                  |
| --------------------- | ------------------------------ |
| `status`              | `"ok"`                         |
| `device`              | `"cuda"`                       |
| `steps`               | > 0                            |
| `peak_mem_gb`         | > 0 — 峰值已分配设备内存（GB） |
| `loss` / `final_loss` | 有限值，下降                   |
| `duration_s`          | 墙上时间                       |

`peak_mem_gb` 是你给下一次 run 定规模的依据。checkpoint 在 `work/runs/<run-id>/ckpt/`。

### 2.5 启动推理线和网关

一条 vLLM 推理线告诉网关：去哪里找 checkpoint，以及怎么启动引擎。把它加进 `distill.yaml`：

```yaml
inference:
  port: 8440
  lines:
    - name: local
      mode: vllm
      model_name: toy-nlu-sft
      gpu: 0
      vllm_port: 8000
      ckpt_root: ./work/runs
      vllm_args: { gpu_memory_utilization: 0.5, max_model_len: 1024 }
```

- `mode: vllm` — 网关为这条线启动并监管一个 vLLM 进程。
- `model_name` — 客户端发送和看到的名字，取个有意义的名字。
- `gpu` — vLLM worker 可用的显卡索引（设了 `CUDA_VISIBLE_DEVICES` 后是 0）。
- `vllm_port` — worker 监听的端口；vLLM 线**必填**。
- `ckpt_root` — 候选 checkpoint 所在的目录；vLLM 线**必填**。网关看它的直接子目录，某个子目录里含 `ckpt/` 或 checkpoint 标记文件即被接受 — 这正是训练写出的 `work/runs/<run-id>/ckpt` 布局。
- `vllm_args` — 传给引擎；`gpu_memory_utilization` 和 `max_model_len` 是共享卡上通常最要紧的两个。

`distill-studio validate` 会检查两个必填键是否都在。

vLLM 本身必须装在导入 server 包的那个解释器里（`python3 -m pip install vllm`）；`distill-studio doctor --json` 以 `vllm` 项报告它。

第一次启动**之前**，先创建一次密钥文件：

```sh
distill-studio-gateway -c ./distill.yaml --init-keys
```

这个命令来自 server 包，会写出 `inference.keys_path`（默认 `./config/keys.json`），权限 `0600`，并把一个 `infer` 密钥和一个 `admin` 密钥各打印一次。不带 `--apply` 重跑会打印 `key file already exists; it was not modified` 并退出 0；`--apply` 会把旧文件备份成 `keys.json.bak.<timestamp>` 再写新的 — 之后每个客户端都要换成新密钥。

`distill-studio` 包装器只把 `--apply`、`--port` 和 `--host` 转发给网关，所以 `--init-keys` 要走上面的 console script（或模块形式 `python3 -m distill_studio_server.inference -c ./distill.yaml --init-keys`）。等价地，`distill-studio-server gateway -c ./distill.yaml --init-keys` 也可以，因为那个入口就是完整的 server CLI。

密钥放环境变量里，别放进要提交的文件：

```sh
export DISTILL_INFER_KEY='<把 infer 密钥粘贴到这里>'
```

永远不要提交 `config/keys.json`，不要把真实密钥贴进文档、截图或聊天，浏览器客户端只给 `infer` 密钥。

启动网关：

```sh
distill-studio gateway -c ./distill.yaml
```

它服务 `inference.port`（8440），并在 `inference.control_port`（8443，设计上只监听回环）上启动监管进程。如果 8443 已被占用，监管进程起不来，进程会以 `Address already in use` 退出；找出并停掉旧进程（`lsof -i :8443`），不要绕开它。临时换端口用 `--port`（会被转发）；`--control-port` 和 `--no-supervisor` 不会被转发，需要时用 console script 或 `serve_gateway.sh`。

默认脚本做同样的事，并且可以后台运行：

```sh
bash presets/scripts/serve_gateway.sh --foreground   # 或省略 --foreground
```

从全局 npm 安装时，脚本在 CLI 包下：`bash "$(npm root -g)/distill-studio/presets/scripts/serve_gateway.sh"`。它也会在密钥文件缺失时创建一个（值不会回显），然后启动网关；`--dry-run` 打印确切的命令、端口和密钥文件状态而不启动任何东西，是检查配置最快的办法。

没有密钥文件的网关仍然回答 `/health`，但每个需要鉴权的端点都返回 401 `unauthorized`，提示是 `run the gateway with --init-keys to create a key file`。这是上面第一步之前的预期状态，不是配置坏了。

检查三个端点：

```sh
curl -s http://127.0.0.1:8440/health
curl -s -H "Authorization: Bearer $DISTILL_INFER_KEY" http://127.0.0.1:8440/v1/models
curl -s -H "Authorization: Bearer $DISTILL_INFER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"toy-nlu-sft","line":"local","messages":[{"role":"user","content":"book a flight to Paris"}]}' \
  http://127.0.0.1:8440/v1/chat/completions
```

- `/health` 不需要密钥。每条线报告 `name`、`mode`、`status`（`online`/`error`）、模型、`ckpt_path`、`candidates_count` 和 `last_error`。刚启动的 vLLM 线在目录和 checkpoint 就绪前会显示 `"last_error": "ckpt_root_missing"` 或 `"no_candidates"`。
- `/v1/models` 返回正在服务的模型名。
- `/v1/chat/completions` 返回 OpenAI 形状的补全，并带一个 `meta` 块（推理线、模型、checkpoint sha、耗时）。`line` 选择推理线；不传就用默认线。

错误使用同一个信封，带 `code`：`unauthorized`（401，没有或未知密钥）、`forbidden`（403，作用域不对）、`line_unavailable`（503，推理线不在线）、`invalid_request`/`invalid_value`（400）。完整列表在 `docs/API.md` 和 `packages/server/src/distill_studio_server/inference/README.md`。

### 2.6 评测你训练出来的 checkpoint

把评测指向训练好的模型，只重放 run 的尾部：

```yaml
eval:
  target: line
```

```sh
distill-studio run --run-id <run-id> --from eval --to report
```

- `eval.target: line` 把每条 heldout 提示发到 `http://127.0.0.1:<inference.port>/v1/chat/completions`，使用 `inference.keys_path` 里的第一个 `infer` 密钥；需要网关在运行且密钥文件存在。用它来给网关实际服务的东西打分。
- `eval.target: local` 改为在进程内用 `transformers` 加载 run 的 checkpoint（`work/runs/<run-id>/ckpt`）。它需要 `[train]` 附加依赖，不需要网关，所以适合 Mac 或没有 vLLM 的机器。

两个目标都已实现。跑不起来时，stage 会以结构化的 `target_unavailable` 错误说明缺什么：缺 `torch`/`transformers`，或 `inference.keys_path` 里没有可用的 `infer` 密钥 → 退出码 4；`training.base_model` 解析不到真实 checkpoint（mock 占位符，或目录不是 transformers checkpoint）→ 退出码 2。网关没在运行不属于"目标缺失"：每条问题记为一条带 `network` 错误类型的失败预测，连续失败达到 `eval.max_consecutive_errors` 后以 `provider_consecutive_errors`（退出码 1）结束，并保留已写出的预测。`eval.target: mock` 始终可用，没有权重也能跑通评测、门禁和报告。

然后读结果：

- `work/eval/<run-id>/summary.json` — `target`、`target_kind`、通过率、逐行结果。
- `work/gate/<run-id>/result.json` — 每道门禁的 `status`、`measured`、`value` 和通俗的 `reason`。
- `work/reports/<run-id>/REPORT.md` — 同样的数字，加上失败样例的可读报告。

门禁没通过时 `distill-studio run` 退出 3，不是 1。改数据或配方；除非这就是明确意图，否则不要降低阈值。

### 2.7 在 Studio 里操作

`distill-studio serve` 跑起来后，打开 <http://127.0.0.1:8427>：

- **模型** — 配置的推理线、状态和它们指向的 checkpoint；可以把一条线切换到 `ckpt_root` 里的另一个候选项并重新加载。切换是 admin 操作，Studio 代理持有 admin 密钥，浏览器从不持有。
- **试跑（Playground）** — 通过 Studio 的同源代理把提示发给某条线。不需要 CORS 配置，页面也不持有 admin 密钥。
- **训练 / 评测 / 报告** — CLI 使用的同一棵 `work/` 目录里的 run、门禁和报告。

非回环部署见 `docs/DEPLOY.md`：绑定地址、CORS 源和反向代理路由。

## 场景 3 — 接入你的编码智能体

CLI 本来就是给智能体驱动的：每条命令都有 `--json` 信封，MCP 服务把同样的命令暴露成工具。你可以只用其一，也可以都用。

### 3.1 安装 skill 或引导块

```sh
distill-studio skills install --for claude      # 用户级
distill-studio skills install --for claude --project   # 仅当前项目
distill-studio skills install --for codex
distill-studio skills install --for workbuddy
distill-studio skills install --for deepseek
distill-studio skills install --for all
```

- Claude 得到 skill 目录（`~/.claude/skills/distill-studio/`，加 `--project` 则是 `<project>/.claude/skills/...`）。
- Codex 得到 `~/.codex/AGENTS.md` 里的标记块，或项目的 `AGENTS.md`；DeepSeek 得到 `~/.deepseek/AGENTS.md`；WorkBuddy 得到 `~/.workbuddy/skills/` 或它 `AGENTS.md` 里的标记块。
- 不存在的 harness 目录会报告为 `manual`，并给出手工步骤；命令仍然退出 0。
- 重跑只替换标记块或受管的 skill，没有变化时报告 `unchanged`。

先看会发生什么，不写任何文件：

```sh
distill-studio skills install --for all --dry-run --json
```

`distill-studio agent-setup --for all` 是两个"只有一个显然位置"的 harness 的快捷方式：Codex 的引导块和 Claude 的 skill。

### 3.2 注册 MCP 服务

`distill-studio mcp` 是一个 stdio 上的 JSON-RPC 2.0 服务，提供 16 个 `ds_*` 工具 — 项目、配置、doctor、数据、合成、训练、评测、门禁、报告、run、状态、serve 信息和网关操作。所有支持 stdio MCP 的 harness 都用同一个入口：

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

- **Claude Code** — 把上面的块放进项目根目录的 `.mcp.json`，或者从 shell 注册：

  ```sh
  claude mcp add distill-studio -e DISTILL_STUDIO_PYTHON=/path/to/python3 -- distill-studio mcp
  ```

- **Codex** — 在 harness 的 MCP 设置文件里用同样的 JSON；从检出运行时，把 `"command"` 设成 `packages/cli/bin/distill-studio.js` 的绝对路径，`"args"` 保持 `["mcp"]`。
- **WorkBuddy / DeepSeek / 其他** — 在各自保存 stdio 服务定义的地方用同样的形状。

`env` 项固定工具调用使用的解释器，这正是设置 `DISTILL_STUDIO_PYTHON` 的价值所在。启动服务时不要带其他参数，也不要动 stdout：它只承载协议帧。

### 3.3 能用的提示词

把下面这些粘贴进装了 skill 或 MCP 服务的 harness。它们这样写，是为了让智能体自己选命令、自己读 `--json`。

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

harness 的细节 — 每个 harness 的路径、幂等性、WSL 注意事项和排错表 — 在 `docs/HARNESSES.md`；工具参考在 `docs/MCP.md` 和 `mcp/README.md`。完整中文指南见 [AGENT-GUIDE.md](AGENT-GUIDE.md)（英文版 [`docs/AGENT-GUIDE.md`](../AGENT-GUIDE.md)）。

### 3.4 自检集成

```sh
scripts/verify-harness.sh all --allow-skip
```

对每个选中的 harness，脚本会装进一个一次性 `HOME`，重复安装一次证明幂等，然后在一个一次性项目里跑 CLI 闭环（`doctor` → `init` → `data freeze` → `run --from render --to report` → `report`）。它对每个 harness 打印 `PASS`、`FAIL` 或 `SKIP`，保留 JSON 载荷和一份 `summary.txt` 作为证据，并且从不写你真实的 harness 目录。

## 故障排查

| 现象（错误码）                                                              | 原因                                                                                                          | 修法                                                                                                                                                         |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `adapter_unavailable` — "needs optional dependencies … torch, transformers" | 运行 pipeline 的解释器里没装 `[train]` 附加依赖。                                                             | 用 `doctor` 报告的那个解释器执行 `python3 -m pip install 'distill-studio-pipeline[train]'`；重跑 `doctor`。                                                  |
| `Using the Trainer with PyTorch requires accelerate>=1.1.0`                 | 你的 `transformers` 比附加依赖里的 `accelerate` 新。                                                          | 在同一个解释器里执行 `python3 -m pip install 'accelerate>=1.1.0'`。                                                                                          |
| `engine_failed` — "The engine did not return a JSON envelope"               | 有别的输出在信封之前写进了 stdout：旧版 pipeline、`sitecustomize` 钩子，或往 stdout 打印的 `command` 适配器。 | 确认 `DISTILL_STUDIO_PYTHON` 指向预期的解释器；自定义 `command` 适配器要把日志写到 stderr，`sft` 适配器已经如此。                                            |
| `eval.target: line` 报 `target_unavailable`                                 | `inference.keys_path` 不存在、读不了，或里面没有 `infer` 作用域的密钥（退出码 4）。                           | 执行 `distill-studio-gateway -c ./distill.yaml --init-keys` 写出密钥文件，再重跑 eval stage。                                                                |
| `eval.target: local` 报 `target_unavailable`                                | 缺 `torch`/`transformers`（退出码 4），或 run 没有 checkpoint 且 `training.base_model` 也不是（退出码 2）。   | 装 `[train]` 附加依赖；确认 `work/runs/<run-id>/ckpt/config.json` 存在，或把 `training.base_model` 指向 checkpoint。                                         |
| `eval.target: line` 报 `provider_consecutive_errors`                        | 密钥被接受，但网关连不上，或每个请求都以同一个 provider 错误失败。                                            | 启动网关，然后 `run --run-id <run-id> --from eval --to report`；失败预测仍保留在 `work/eval/<run-id>/predictions.jsonl`。                                    |
| `line_unavailable`（503）                                                   | 推理线不是 `online`：没装 vLLM、worker 挂了，或 `ckpt_root` 里没有候选。                                      | `python3 -m pip install vllm`；读 `/health` 里的 `last_error`；确认 `ckpt_root` 下是含嵌套 `ckpt/` 的 run 目录。                                             |
| `/v1/models` 返回 401 `unauthorized`                                        | 没有密钥文件，或 `--init-keys --apply` 换文件后密钥过期。                                                     | 用当前 `config/keys.json` 里的密钥发 `Authorization: Bearer $DISTILL_INFER_KEY`；用 `distill-studio-gateway --init-keys` 创建文件。                          |
| `doctor` 里 `model_weights` warn                                            | `paths.models_dir/<preset>` 不存在。                                                                          | `distill-studio models download-guide <preset>`，在项目目录执行打印出的命令之一，或设置 `training.base_model`。                                              |
| 训练器报 `base model path does not exist`                                   | 相对的 `training.base_model` 被按 shell 的工作目录解析了。                                                    | 用绝对路径，或从项目目录运行 CLI。                                                                                                                           |
| `ports` warn：service 8427 被占用                                           | 另一个 Studio（或其他进程）占着端口。                                                                         | 停掉它，或改 `service.port` / 给 `serve` 传 `--port`。                                                                                                       |
| `ports` warn：inference 8440 被占用                                         | 已有网关在跑，或别的服务占了端口。                                                                            | 复用正在跑的网关，或改 `inference.port`（`gateway` 传 `--port`）。                                                                                           |
| 监管进程退出：8443 上 `Address already in use`                              | 旧网关还占着监管控制端口。                                                                                    | 停掉那个进程（`lsof -i :8443`）再启动。包装器不转发 `--control-port`；确实需要别的端口就用 `distill-studio-gateway` 或 `serve_gateway.sh --control-port N`。 |
| `run` 报 `error [invalid_value]: No data version is frozen yet`             | 项目还没有冻结的数据版本。                                                                                    | `distill-studio data freeze --name toy-v1 --source template:toy-nlu`，再 `run`。                                                                             |
| `env_python_missing` / `env_pipeline_missing`                               | CLI 找不到 Python 3.10+，或那个解释器没有 pipeline。                                                          | 两个都装（Release 的 wheel，或 `pip install distill-studio-server distill-studio-pipeline`），或 `export DISTILL_STUDIO_PYTHON=/path/to/venv/bin/python`。   |
| `serve` / `gateway` 报 `env_server_missing`                                 | 选中的解释器里没装 server 包。                                                                                | `python3 -m pip install distill-studio-server`（或 Release 的 wheel `./dist/distill_studio_server-0.1.3-py3-none-any.whl`）。                                |
| run 很慢，步进条几乎不动                                                    | `max_len` 很大却用 micro batch 1，或者是 MPS。                                                                | CUDA 上加大 `micro_batch`，降低 `max_len`，并接受 Mac 本来就慢。                                                                                             |

退出码到处一致：`0` 成功，`1` 执行失败，`2` 配置/用法错误，`3` 门禁未通过，`4` 环境缺失。

## 接下来读什么

- [`docs/CONFIG.md`](../CONFIG.md) — `distill.yaml` 的每个键、类型和默认值。
- [`docs/ADAPTERS.md`](../ADAPTERS.md) — 训练、推理、判分和脚本契约。
- [`docs/DEPLOY.md`](../DEPLOY.md) — 长驻服务、Docker、CORS 和升级。
- [`docs/FAQ.md`](../FAQ.md) — 按错误码的简短回答。
- [`docs/HARNESSES.md`](../HARNESSES.md)、[`docs/MCP.md`](../MCP.md) — 智能体接口全貌。
- `presets/README.md` — 模型预设及其默认配方。
