# Training on your own machine — three scenarios

This is the step-by-step guide for a first-time user who wants to do more than
the mock demo: train a small model on a Mac, train on a Linux machine with an
NVIDIA GPU and serve it, and hand the whole workflow to a coding agent.

`docs/QUICKSTART.md` stays the five-minute mock version. This page is the long
form: install, environment check, model weights, real `sft` training, inference
gateway, evaluation of the checkpoint you just trained, and agent integration.
Every command below was checked against the actual CLI and engine of this
release, and each step names what you should see when it worked.

## What this release does

Both paths work end to end in v0.1.2: the mock path needs nothing but Node and
Python, and the real-training path works as soon as the `[train]` extra and a
checkpoint are in place.

| Piece                               | What this release does                                                                                                                                                                             | What you need                                               |
| ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| `run --adapter sft` through the CLI | Trains, writes the checkpoint and `metrics.json`, records the run `succeeded`, and exits 0 with one JSON envelope. The trainer's per-step log goes to stderr, so it never mixes with the envelope. | The `[train]` extra and model weights — see 1.2.            |
| `eval.target: line`                 | Scores each heldout prompt through the running gateway's `/v1/chat/completions`, on the first configured line, with the first `infer` key from `inference.keys_path`.                              | A running gateway and a key file — see scenario 2.          |
| `eval.target: local`                | Loads this run's checkpoint (`work/runs/<run-id>/ckpt`, or `training.base_model` when the run has none) in-process with `transformers`; no gateway and no vLLM.                                    | The `[train]` extra and a real checkpoint — see scenario 1. |

Everything else in this guide is what the release does: the `[train]` extra
installs `accelerate`, `doctor` detects an Apple GPU through MPS, and the `sft`
adapter writes `metrics.json` into the run directory the train stage reads (and a
copy inside `ckpt/`).

When a target cannot run, the reason is a structured `target_unavailable` error
(exit 4 when `torch`/`transformers` or the key file is missing, exit 2 when the
configuration points at no real weights) with a hint naming the fix — see the
troubleshooting table at the end.

## Scenario 0 — prepare the machine and see the whole picture

Do this once. It takes about ten minutes plus downloads, and it proves the
toolchain before you spend time on weights.

### 0.1 Prerequisites

- **Node.js 18 or newer** — `node --version`. CI uses 22.
- **Python 3.10 or newer** — `python3 --version`. The pipeline, the server and
  training all run in this interpreter.

If Python is not on your `PATH`, or you keep it in a virtual environment, point
the CLI at it before anything else:

```sh
export DISTILL_STUDIO_PYTHON=/path/to/venv/bin/python
```

`distill-studio doctor` reports which interpreter it selected, so a wrong value
shows up immediately.

### 0.2 Install the Python engine

Until the packages are published on PyPI, install the two wheels attached to the
GitHub Release (see the repository README Quickstart):

```sh
gh release download v0.1.2 -R sparklumina/distill-studio -D ./dist
python3 -m pip install ./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl ./dist/distill_studio_server-0.1.2-py3-none-any.whl
```

Once published on PyPI, `python3 -m pip install distill-studio-server distill-studio-pipeline`
is the equivalent command; from a repository checkout, contributors install
editable with `pip install -e ./packages/server -e ./packages/pipeline`.

That is the mock-capable engine. Real training additionally needs the training
extra, which pulls `torch`, `transformers`, `trl` and `peft`:

```sh
python3 -m pip install 'distill-studio-pipeline[train]'
# from the downloaded wheels instead:
#   python3 -m pip install --find-links ./dist 'distill-studio-pipeline[train]'
```

Run both commands with the same interpreter, and use the one named by
`DISTILL_STUDIO_PYTHON` if you set it. On Apple silicon the same extra installs
the MPS-capable `torch` build; there is nothing else to configure.

### 0.3 Install the CLI and the Studio UI

From the same release assets (current):

```sh
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.2.tgz ./dist/sparklumina-distill-studio-0.1.2.tgz
export PATH="$HOME/.local/bin:$PATH"
# equivalent, once published on npm:
#   npm install -g distill-studio @sparklumina/distill-studio
```

`--prefix "$HOME/.local"` installs the two npm packages under your home
directory without administrator rights; if your npm global directory is already
user-writable, plain `npm install -g` works too, or use `sudo npm install -g`
for a system-wide install. Installing fetches their declared dependencies once
from the npm registry (`yaml`; `react`, `react-dom`, `react-router-dom`).

`distill-studio` is the CLI; `@sparklumina/distill-studio` is the Studio web app.
Installing both lets `distill-studio serve` host the UI automatically. Without
the web package, `serve` still starts the API and `/` returns a JSON hint naming
the install command.

**Working from a source checkout instead?** Pack the two npm packages and
install the tarballs; this is also how the release artifacts are produced, and it
is what the release rehearsal does:

```sh
npm ci
npm run build
npm pack --workspace packages/cli --pack-destination .
npm pack --workspace packages/web --pack-destination .
npm install -g --prefix "$HOME/.local" ./distill-studio-<version>.tgz ./sparklumina-distill-studio-<version>.tgz
export PATH="$HOME/.local/bin:$PATH"
```

Confirm the install:

```sh
distill-studio --version
```

Exit code 0 and one version number. The npm packages, the Python distributions
and the container image always share that number — see `docs/RELEASE.md`.

### 0.4 Create a project

From the release assets (current):

```sh
npx ./dist/create-distill-studio-0.1.2.tgz demo --template toy-nlu
cd demo
```

Once published on npm, `npx create-distill-studio demo --template toy-nlu` is
the equivalent. The generator is offline: it copies a self-contained project
(`distill.yaml`, a `domain/` pack, a README, `.gitignore`) and installs nothing.

Inside a repository checkout you can also skip npm entirely:

```sh
node packages/cli/bin/distill-studio.js init demo --template toy-nlu
```

Expected: `Initialized .../demo/distill.yaml (project demo)` and three `next:`
lines. Templates are `toy-nlu`, `structured-extract`, `chat-assistant` and
`minimal`.

### 0.5 Run the mock pipeline first (one minute)

Before touching weights, prove that configuration, data, evaluation and gates
work on this machine:

```sh
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run
distill-studio report
```

What you should see:

- `validate` → exit 0 and `Configuration is valid: <path>`.
- `data freeze` → `data version v-935968af447639 (toy-v1)`, `counts: train=60
heldout=30 corpus=90`, `guards: pass=6 warn=0 fail=0`.
- `run` → exit 0, `verdict pass`, gate `pass_rate: pass (93.3% vs >= 0.85)`.
- `report` → `work/reports/<run-id>/REPORT.md` and `report.json`.

Exit code 3 means the run finished but a gate failed; exit code 2 is a
configuration or usage error; exit code 4 is an environment gap. Every command
also accepts `--json` and prints exactly one envelope.

### 0.6 Read `distill-studio doctor --json`

```sh
distill-studio doctor --json
```

Exit code 0 means no item is `fail`. `warn` items are normal on a demo machine.
The envelope's `data.items` is an array; read it one row at a time.

| Item               | `ok` means                                                 | `warn` / `fail` means                                     | What to do                                                                                                                                                  |
| ------------------ | ---------------------------------------------------------- | --------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `node`             | Node.js 18 or newer                                        | `fail`: older than 18                                     | Install Node 18+ (CI uses 22).                                                                                                                              |
| `python`           | A usable Python 3.10+ was found                            | `fail`: none found or `DISTILL_STUDIO_PYTHON` is unusable | Install Python 3.10+, or export `DISTILL_STUDIO_PYTHON`.                                                                                                    |
| `pipeline_package` | That interpreter imports `distill_studio_pipeline`         | `fail`: package missing for that interpreter              | `python3 -m pip install distill-studio-pipeline` (or the Release wheel `./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl`), into the same interpreter. |
| `gpu`              | A usable accelerator was found: NVIDIA, or Apple MPS       | `warn`: no usable accelerator for that interpreter        | See the three outcomes below.                                                                                                                               |
| `disk`             | The work root is writable and has free space               | `warn`: under 1 GiB free; `fail`: not writable            | Free space or fix `paths.work_root`.                                                                                                                        |
| `ports`            | `service.port` (8427) and `inference.port` (8440) are free | `warn`: one is busy; `skip`: probing unsupported          | Stop the process or change the port in `distill.yaml`.                                                                                                      |
| `model_weights`    | `paths.models_dir/<training.preset>` exists                | `warn`: weights missing; `skip`: no preset set            | `distill-studio models download-guide <preset>` and run a printed command.                                                                                  |
| `vllm`             | `import vllm` worked in the same interpreter               | `warn`: vLLM not installed                                | Only needed for `mode: vllm` lines: `python3 -m pip install vllm`.                                                                                          |

`warn` is informational: a mock demo passes with `gpu`, `model_weights` and
`vllm` all warning. Only `fail` sets exit code 4.

#### The three GPU outcomes

1. **NVIDIA card detected** (`gpu: ok`, detail starts with `NVIDIA GPU:` and
   names the card and its total memory). Go to Scenario 2. The detail is a total
   memory figure; the recipe below starts small on purpose.
2. **Apple silicon, no NVIDIA** (`gpu: ok`). `doctor` asks the interpreter it
   selected whether Metal is usable and reports
   `Apple GPU (MPS): real training available (slow)`. Go to Scenario 1. If
   `torch` is not installed in that interpreter yet, the item becomes
   `gpu: warn` with `Apple GPU (MPS) is present but torch is not installed` and
   the install hint; install the `[train]` extra and re-run. You can always check
   by hand:

   ```sh
   python3 -c "import torch; print(torch.backends.mps.is_available())"
   ```

3. **No GPU at all** (`gpu: warn`: `No NVIDIA GPU detected; mock training is
available for demos and CI`). Training on the CPU is possible but not useful
   for a real model. Stay on `adapter: mock` (demos, data quality, gates), use
   `adapter: command` to drive a trainer you already run elsewhere, or move the
   project to a machine with a GPU. The project directory and `distill.yaml` are
   portable.

## Scenario 1 — a Mac without an NVIDIA GPU (slow but real training)

Target: a real `sft` run on Apple silicon that writes a checkpoint and a
`metrics.json`. Expect minutes, not seconds, for a 0.6B model, and treat the
result as a smoke test of the whole path rather than a quality result.

### 1.1 Install the training stack

```sh
python3 -m pip install 'distill-studio-pipeline[train]'
```

`torch` from this extra is the MPS build on Apple silicon. MPS is selected
automatically when it is available; there is no config key to switch it on. The
extra also installs `accelerate`, which `transformers.Trainer` imports; on an
older release without it the run stops with
`Using the Trainer with PyTorch requires accelerate`, and
`python3 -m pip install 'accelerate>=1.1.0'` fixes it.

### 1.2 Download the base weights

Ask the CLI for the commands of a preset instead of guessing paths:

```sh
distill-studio models download-guide qwen3-0.6b
```

It prints three interchangeable commands and whether the target directory is
already populated:

```text
preset: qwen3-0.6b
models_dir: ./work/models (not present)
hf: huggingface-cli download Qwen/Qwen3-0.6B --local-dir ./work/models/qwen3-0.6b
modelscope: modelscope download --model Qwen/Qwen3-0.6B --local_dir ./work/models/qwen3-0.6b
mirror: HF_ENDPOINT=https://hf-mirror.com huggingface-cli download Qwen/Qwen3-0.6B --local-dir ./work/models/qwen3-0.6b
```

Pick exactly one:

- **Hugging Face** (`huggingface-cli`): the default; needs the
  `huggingface_hub` CLI and network access.
- **ModelScope** (`modelscope`): `python3 -m pip install modelscope`, useful
  where ModelScope is the faster or allowed route.
- **hf-mirror** (the `HF_ENDPOINT=...` variant): same command, different
  endpoint, for networks where huggingface.co is slow.

Run the command **from the project directory** so the relative `./work/models`
lands inside the project. Expect about 1.2–1.5 GB of weights for
`qwen3-0.6b` — a 0.6B model in `safetensors` plus the tokenizer files.

There is no `models pull` command in this release: `distill-studio models` has
`list` and `download-guide`, and downloading is deliberately left to the
printed command. Re-run `download-guide` afterwards; `(not present)` becomes
`(present)` when the directory exists.

Where the weights must end up:

- **Default**: `paths.models_dir/<training.preset>`, which is
  `./work/models/qwen3-0.6b` in the toy project.
- **Anywhere else**: set `training.base_model` to that path. Use an **absolute**
  path unless you always launch the CLI from the project directory: the value is
  handed to the trainer as written, so a relative path is resolved against the
  process's working directory, not against `distill.yaml`.

`doctor` checks exactly this path and warns when it is missing.

### 1.3 Switch the project to real training

Edit `distill.yaml` at the project root. Keep everything else and change the
`training` block; the full replacement for the toy template is:

```yaml
training:
  adapter: sft
  preset: qwen3-0.6b
  params: { epochs: 1, max_len: 256, micro_batch: 1, global_batch: 4, warmup_steps: 1 }
```

What each line does:

- `adapter: sft` — the real full-parameter trainer instead of the mock.
- `preset: qwen3-0.6b` — selects the tiny base model and its default recipe
  (the recipe is overridden by the line below).
- `epochs: 1` — one pass over 60 rows; enough to prove the loop.
- `max_len: 256` — short sequences keep memory and time down.
- `micro_batch: 1` with `global_batch: 4` — one sequence per step, gradients
  accumulated four times, so the effective batch is four on a small machine.
- `warmup_steps: 1` — a single step of learning-rate warmup; the default 20
  would exceed the whole run.

If the weights live outside `./work/models/qwen3-0.6b`, add `base_model:`
under `training` with that path. Prefer an absolute path — the trainer receives
the value as written, so a relative path is resolved against your shell's
working directory.

Validate before running — this catches a bad enum or an unknown preset in one
second:

```sh
distill-studio validate
```

To see the plan without training, use the dry run; it prints the adapter, the
preset, the dataset and the sample count, and writes nothing:

```sh
distill-studio train --dry-run
```

### 1.4 Freeze the data and run

```sh
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --adapter sft
```

The freeze is the same one the mock demo used: `template:toy-nlu` reads the
seeds and heldout split bundled with the installed packages. The other accepted
forms are `dir:<path>`, `file:<path>` and `synth:<run>`; a bare id such as
`toy-nlu` is a usage error.

`--adapter sft` overrides `training.adapter` for this run only, so a failed
experiment does not force you to edit the file back and forth.

Training runs, writes the checkpoint and records the run as `succeeded` with
`verdict: pass`, and the command exits 0 with its usual single JSON envelope.
`transformers` still prints its per-step metrics dict and its `train_runtime`
summary, and the trainer's progress bars keep running; all of that goes to
stderr, which is where the human-readable summary lives. Add `--json` when you
want the envelope on stdout.

What is left in the run directory (see 1.5): every stage recorded `succeeded`,
`metrics.json` in the run directory, and `REPORT.md` written.

Expected numbers on Apple silicon for this recipe: 60 rows, `max_len` 256,
micro batch 1, global batch 4 → about 15 optimizer steps; roughly 1–3 minutes
of training for `qwen3-0.6b`, dominated by model load and the first step. Memory
stays in the low single-digit GB with these settings. Leave **at least 5 GB
free on disk** before you start: the weights (1.2–1.5 GB) plus the checkpoint
copy of the same model plus logs.

### 1.5 Read the result

Look at the run directory:

```sh
ls work/runs/
```

Every run gets `work/runs/<run-id>/` with `ckpt/`, `dataset.jsonl`,
`manifest.json`, `metrics.json`, `params.json`, `logs/`, `state.json` and
`train.log`. The train stage reads `work/runs/<run-id>/metrics.json`; the
checkpoint keeps a byte-identical copy at `ckpt/metrics.json` for a standalone
`train_sft.sh` run. Read either one:

```sh
python3 -m json.tool work/runs/<run-id>/metrics.json
```

The keys that matter:

| Key                   | Expected                       | Meaning                                                                                                                                |
| --------------------- | ------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------- |
| `status`              | `"ok"`                         | The adapter finished.                                                                                                                  |
| `adapter`             | `"sft"`                        | Which adapter trained; `"mock"` for the demo run.                                                                                      |
| `device`              | `"mps"` (Apple GPU)            | The device torch actually used: `cuda`, `mps`, or `cpu` when neither is available. A torch build without Metal support prints `"cpu"`. |
| `steps`               | > 0, e.g. 15                   | Optimizer steps taken.                                                                                                                 |
| `loss` / `final_loss` | finite numbers, gently falling | The loss curve; a short run over 60 rows moves little.                                                                                 |
| `train_tokens`        | a few thousand                 | Tokens in one pass over the data.                                                                                                      |
| `duration_s`          | seconds to minutes             | Wall clock for the training loop.                                                                                                      |
| `peak_mem_gb`         | small, > 0 on MPS              | Device memory. CUDA reports the true peak; MPS reports the figure allocated at the end of the run, so read it as a lower bound.        |

The checkpoint is `work/runs/<run-id>/ckpt/` and contains `config.json`,
`model.safetensors`, the tokenizer files and `training_args.bin`. That directory
is a complete model: it can be loaded by `transformers` and served by vLLM.

**Recovery: replay the tail of the run.** Nothing needs to be copied — the
metrics are already where the pipeline expects them. Replay only the stages
after training:

```sh
distill-studio run --run-id <run-id> --from eval --to report
```

Expected: exit 0, every stage listed, `gate pass_rate: pass` and
`work/reports/<run-id>/REPORT.md` written with the verdict (it was already
written by the failed-exit run; the replay refreshes it). Re-running
`distill-studio status` lists the same run.

**Alternative that completes in one go.** Use the `command` adapter to run the
same reference trainer as a subprocess, which sends its output to the run log
instead of stdout:

```yaml
training:
  adapter: command
  preset: qwen3-0.6b
  base_model: /absolute/path/to/models/qwen3-0.6b
  command: ['python3', '-m', 'distill_studio_pipeline.scripts.train_sft']
  params: { epochs: 1, max_len: 256, micro_batch: 1, global_batch: 4, warmup_steps: 1 }
```

`distill-studio run` then finishes normally with `verdict pass`, and the
run-level `metrics.json` exists without any copying. The `base_model` path must
be absolute here: the adapter runs the command from the run directory. Use the
interpreter named by `DISTILL_STUDIO_PYTHON` as the first element if `python3`
is not the one with `torch` installed.

### 1.6 Watch it in the Studio

```sh
distill-studio serve
```

Open <http://127.0.0.1:8427>. The Train page (训练) lists the run with its
stages, the loss curve, the log and the artifacts; the stage list shows
`train` in green for a successful run. `service.host` and `service.port` change
the address, and `--port` overrides the port without editing the file.

## Scenario 2 — Linux with an NVIDIA GPU: train, serve, evaluate

This is the production-shaped path: real SFT on CUDA, an inference line served by
vLLM, the gateway in front of it, and an evaluation of the checkpoint you just
produced.

### 2.1 Confirm the GPU, then pick one

```sh
nvidia-smi
```

Check the driver, the CUDA version and which cards are actually free. Then pin
the process to one card for the whole session — training, and later the vLLM
worker:

```sh
export CUDA_VISIBLE_DEVICES=0
```

With that variable set, the chosen card is index 0 inside the process, so
`inference.lines[].gpu: 0` refers to it. This also keeps the run off cards other
people are using.

### 2.2 Install the engine and the training extra

Install the engine from the release wheels (see 0.2), or once published on PyPI
run `python3 -m pip install distill-studio-server distill-studio-pipeline`,
then the training extra:

```sh
python3 -m pip install ./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl ./dist/distill_studio_server-0.1.2-py3-none-any.whl
# training extra from the downloaded wheels (once published on PyPI: pip install 'distill-studio-pipeline[train]')
python3 -m pip install --find-links ./dist 'distill-studio-pipeline[train]'
```

Use a virtual environment (`python3 -m venv .venv && . .venv/bin/activate`) or a
dedicated environment; a CUDA `torch` build is large and should not be mixed
into a system Python.

If a run fails with `Using the Trainer with PyTorch requires accelerate>=1.1.0`,
your `transformers` is newer than the extra's `accelerate` pin:
`python3 -m pip install 'accelerate>=1.1.0'` in the same environment fixes it.

### 2.3 Download the weights

```sh
distill-studio models download-guide qwen3-0.6b
```

Run one of the three printed commands from the project directory. On a shared
machine, prefer a data volume with room for the weights plus one checkpoint
copy, and set `training.base_model` to that absolute path instead of relying on
`./work/models`.

Confirm with the `model_weights` item of `distill-studio doctor --json`: it
should say `ok` and name the directory.

### 2.4 Configure and train

Same `training` block as Scenario 1, with one addition — the preset recipe
bounds memory, but a first real run should still start at one epoch:

```yaml
training:
  adapter: sft
  preset: qwen3-0.6b
  params: { epochs: 1, max_len: 512, micro_batch: 2, global_batch: 8, warmup_steps: 2 }
```

`global_batch` must be divisible by `micro_batch` — the trainer accumulates
`global_batch / micro_batch` micro steps. Raise `micro_batch` until memory is
comfortable, then stop; do not raise it to fill the card.

```sh
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --adapter sft
```

`run --adapter sft` behaves on CUDA exactly as in 1.4: training finishes, the
checkpoint and `metrics.json` are complete, the run is recorded `succeeded`, and
the command exits 0 with one JSON envelope. The trainer's step log goes to
stderr. The `command` adapter block from 1.5 is an alternative if you want your
own launcher in front of the trainer. Everything downstream (gateway,
evaluation, Studio) only needs the checkpoint directory, so this does not change
the rest of the scenario.

Expect tens of seconds to a couple of minutes on one modern card for 60 rows.
Read the metrics with
`python3 -m json.tool work/runs/<run-id>/metrics.json` (the checkpoint keeps a
copy at `ckpt/metrics.json`):

| Key                   | Expected on CUDA                         |
| --------------------- | ---------------------------------------- |
| `status`              | `"ok"`                                   |
| `device`              | `"cuda"`                                 |
| `steps`               | > 0                                      |
| `peak_mem_gb`         | > 0 — peak allocated device memory in GB |
| `loss` / `final_loss` | finite, falling                          |
| `duration_s`          | wall clock                               |

`peak_mem_gb` is how you size the next run. The checkpoint is
`work/runs/<run-id>/ckpt/`.

### 2.5 Start the inference line and the gateway

A vLLM line tells the gateway where to find checkpoints and how to start the
engine. Add it to `distill.yaml`:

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

- `mode: vllm` — the gateway starts and supervises a vLLM process for this line.
- `model_name` — the name clients send and see; pick something meaningful.
- `gpu` — the card index the vLLM worker may use (0 after
  `CUDA_VISIBLE_DEVICES`).
- `vllm_port` — the port the worker listens on; **required** for a vLLM line.
- `ckpt_root` — the directory holding candidate checkpoints; **required** for a
  vLLM line. The gateway looks at its immediate subdirectories and accepts one
  when it contains a `ckpt/` directory or a checkpoint marker file, which is
  exactly the `work/runs/<run-id>/ckpt` layout training writes.
- `vllm_args` — passed to the engine; `gpu_memory_utilization` and
  `max_model_len` are the two that usually matter on a shared card.

`distill-studio validate` checks that both required keys are present.

vLLM itself must be installed in the interpreter that imports the server
package (`python3 -m pip install vllm`); `distill-studio doctor --json` reports
it as the `vllm` item.

Create the key file **once**, before the first start:

```sh
distill-studio-gateway -c ./distill.yaml --init-keys
```

That command comes from the server package and writes `inference.keys_path`
(`./config/keys.json` by default) with mode `0600`, printing one `infer` key and
one `admin` key a single time. Re-running it without `--apply` prints
`key file already exists; it was not modified` and exits 0; `--apply` backs up
the old file as `keys.json.bak.<timestamp>` and writes a new one — every client
then needs the new keys.

The `distill-studio` wrapper forwards only `--apply`, `--port` and `--host` to
the gateway, so `--init-keys` must go through the console script above (or the
module form `python3 -m distill_studio_server.inference -c ./distill.yaml
--init-keys`). Equivalently, `distill-studio-server gateway -c ./distill.yaml
--init-keys` works, because that entry point is the full server CLI.

Keep the key in your environment, not in a file you commit:

```sh
export DISTILL_INFER_KEY='<paste the infer key here>'
```

Never commit `config/keys.json`, never paste a real key into a document, a
screenshot or a chat, and give browser clients the `infer` key only.

Start the gateway:

```sh
distill-studio gateway -c ./distill.yaml
```

It serves `inference.port` (8440) and starts the supervisor on
`inference.control_port` (8443, which is loopback-only by design). If something
already owns 8443, the supervisor cannot start and the process exits with
`Address already in use`; find and stop the old process (`lsof -i :8443`) rather
than working around it. For a one-off different port, `--port` is forwarded;
`--control-port` and `--no-supervisor` are not, so use the console script or
`serve_gateway.sh` when you need those.

The default script does the same and can run in the background:

```sh
bash presets/scripts/serve_gateway.sh --foreground   # or omit --foreground
```

From a global npm install the script lives under the CLI package:
`bash "$(npm root -g)/distill-studio/presets/scripts/serve_gateway.sh"`. It also
creates a missing key file (values are never echoed) and then starts the
gateway; `--dry-run` prints the exact commands, ports and key-file state without
starting anything, which is the quickest way to check a configuration.

A gateway with no key file still answers `/health`, but every authenticated
endpoint returns 401 `unauthorized` with the hint
`run the gateway with --init-keys to create a key file`. That is the expected
state before step one above, not a broken configuration.

Check the three endpoints:

```sh
curl -s http://127.0.0.1:8440/health
curl -s -H "Authorization: Bearer $DISTILL_INFER_KEY" http://127.0.0.1:8440/v1/models
curl -s -H "Authorization: Bearer $DISTILL_INFER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"toy-nlu-sft","line":"local","messages":[{"role":"user","content":"book a flight to Paris"}]}' \
  http://127.0.0.1:8440/v1/chat/completions
```

- `/health` needs no key. Each line reports `name`, `mode`, `status`
  (`online`/`error`), the model, `ckpt_path`, `candidates_count` and
  `last_error`. A freshly started vLLM line reads
  `"last_error": "ckpt_root_missing"` or `"no_candidates"` until the directory
  and a checkpoint exist.
- `/v1/models` returns the served model names.
- `/v1/chat/completions` returns an OpenAI-shaped completion with a `meta` block
  (line, model, checkpoint sha, timings). `line` selects the line; without it
  the gateway uses the default line.

Errors use one envelope with a `code`: `unauthorized` (401, no or unknown key),
`forbidden` (403, wrong scope), `line_unavailable` (503, the line is not
online), `invalid_request`/`invalid_value` (400). `docs/API.md` and
`packages/server/src/distill_studio_server/inference/README.md` have the full
list.

### 2.6 Evaluate the checkpoint you trained

Point evaluation at the trained model and replay just the tail of the run:

```yaml
eval:
  target: line
```

```sh
distill-studio run --run-id <run-id> --from eval --to report
```

- `eval.target: line` sends each heldout prompt through
  `http://127.0.0.1:<inference.port>/v1/chat/completions`, using the first
  `infer` key from `inference.keys_path`; it needs the gateway running and a key
  file. Use this to score what the gateway actually serves.
- `eval.target: local` loads the run's checkpoint
  (`work/runs/<run-id>/ckpt`) in-process with `transformers` instead. It needs
  the `[train]` extra and no gateway, so it is the option for a Mac or a
  machine without vLLM.

Both targets are implemented. When one cannot run, the stage stops with a
structured `target_unavailable` error naming what is missing: exit 4 when
`torch`/`transformers` is absent or `inference.keys_path` has no usable `infer`
key, and exit 2 when `training.base_model` resolves to no real checkpoint (the
mock placeholder, or a directory that is not a transformers checkpoint). A
gateway that is not running is not a missing target: each question is recorded
as a failed prediction with a `network` error kind, and the run stops with
`provider_consecutive_errors` (exit 1) once `eval.max_consecutive_errors` is
reached, keeping the predictions written so far. `eval.target: mock` always
works and exercises evaluation, gates and the report without weights.

Then read the result:

- `work/eval/<run-id>/summary.json` — `target`, `target_kind`, pass rate,
  per-row outcomes.
- `work/gate/<run-id>/result.json` — each gate with `status`, `measured`,
  `value` and a plain-language `reason`.
- `work/reports/<run-id>/REPORT.md` — the same numbers as a readable report
  with failed examples.

A gate that does not pass exits 3 (`distill-studio run`), not 1. Fix the data or
the recipe; do not lower a threshold unless that is the explicit intent.

### 2.7 Drive it from the Studio

With `distill-studio serve` running, open <http://127.0.0.1:8427>:

- **Models (模型)** — the configured lines, their status and the checkpoint they
  point at; switch a line to another candidate from `ckpt_root` and reload it.
  Switching is an admin action, and the Studio proxy holds the admin key, so the
  browser never does.
- **Playground (试跑)** — send a prompt to a line through the Studio's
  same-origin proxy. No CORS entry is needed and the page never holds an admin
  key.
- **Train (训练)** / **Eval (评测)** / **Reports (报告)** — the run, its gates
  and the report from the same `work/` tree the CLI used.

For a non-loopback deployment, see `docs/DEPLOY.md`: bind hosts, CORS origins
and the reverse-proxy routes.

## Scenario 3 — connect your coding agent

The CLI is designed to be driven by an agent: every command has a `--json`
envelope, and the MCP server exposes the same commands as tools. You can use
either or both.

### 3.1 Install the skill or guidance block

```sh
distill-studio skills install --for claude      # user level
distill-studio skills install --for claude --project   # current project only
distill-studio skills install --for codex
distill-studio skills install --for workbuddy
distill-studio skills install --for deepseek
distill-studio skills install --for all
```

- Claude gets a skill directory (`~/.claude/skills/distill-studio/`, or
  `<project>/.claude/skills/...` with `--project`).
- Codex gets a marked block in `~/.codex/AGENTS.md`, or the project
  `AGENTS.md`; DeepSeek gets `~/.deepseek/AGENTS.md`; WorkBuddy gets
  `~/.workbuddy/skills/` or a block in its `AGENTS.md`.
- A harness directory that does not exist is reported as `manual`, with the
  steps to do by hand; the command still exits 0.
- Re-running replaces only the marked block or the managed skill, and reports
  `unchanged` when nothing changed.

Check what would happen first, without writing:

```sh
distill-studio skills install --for all --dry-run --json
```

`distill-studio agent-setup --for all` is the shortcut for the two harnesses
with one obvious home: the Codex guidance block and the Claude skill.

### 3.2 Register the MCP server

`distill-studio mcp` is a JSON-RPC 2.0 server over stdio with 16 `ds_*` tools —
project, config, doctor, data, synthesize, train, eval, gate, report, run,
status, serve info and gateway actions. Every harness that supports stdio MCP
takes the same entry:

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

- **Claude Code** — put the block above in `.mcp.json` at the project root, or
  register it from the shell:

  ```sh
  claude mcp add distill-studio -e DISTILL_STUDIO_PYTHON=/path/to/python3 -- distill-studio mcp
  ```

- **Codex** — same JSON shape in the harness's MCP settings file; from a
  checkout, set `"command"` to the absolute path of
  `packages/cli/bin/distill-studio.js` and keep `"args": ["mcp"]`.
- **WorkBuddy / DeepSeek / anything else** — same shape wherever that harness
  keeps stdio server definitions.

The `env` entry pins the interpreter the tools will use, which is what makes
`DISTILL_STUDIO_PYTHON` worth setting. Start the server with no extra arguments
and leave stdout alone: it carries protocol frames only.

### 3.3 Prompts that work

Paste these into a harness that has the skill or the MCP server. They are
phrased to let the agent choose commands and read `--json` itself.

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

The harness detail — per-harness paths, idempotency, the WSL notes and the
troubleshooting table — is in `docs/HARNESSES.md`; the tool reference is in
`docs/MCP.md` and `mcp/README.md`.

### 3.4 Self-test the integration

```sh
scripts/verify-harness.sh all --allow-skip
```

For every selected harness the script installs into a throwaway `HOME`, repeats
the install to prove idempotency, then runs the CLI closed loop in a throwaway
project (`doctor` → `init` → `data freeze` → `run --from render --to report` →
`report`). It prints `PASS`, `FAIL` or `SKIP` per harness, keeps the JSON
payloads and a `summary.txt` as evidence, and never writes to your real harness
directories.

## Troubleshooting

| Symptom (code)                                                              | Cause                                                                                                                                            | Fix                                                                                                                                                                                                       |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `adapter_unavailable` — "needs optional dependencies … torch, transformers" | The `[train]` extra is not installed in the interpreter that runs the pipeline.                                                                  | `python3 -m pip install 'distill-studio-pipeline[train]'` with the same interpreter `doctor` reports; re-run `doctor`.                                                                                    |
| `Using the Trainer with PyTorch requires accelerate>=1.1.0`                 | Your `transformers` is newer than the extra's `accelerate` pin.                                                                                  | `python3 -m pip install 'accelerate>=1.1.0'` in the same interpreter.                                                                                                                                     |
| `engine_failed` — "The engine did not return a JSON envelope"               | Something else wrote to stdout before the envelope: an old pipeline build, a `sitecustomize` hook, or a `command` adapter that prints to stdout. | Check `DISTILL_STUDIO_PYTHON` points at the interpreter you expect, and make a custom `command` adapter write its log to stderr; the `sft` adapter already does.                                          |
| `target_unavailable` with `eval.target: line`                               | `inference.keys_path` is missing, unreadable, or has no key with the `infer` scope (exit 4).                                                     | Run `distill-studio-gateway -c ./distill.yaml --init-keys` to write the key file, then re-run the eval stage.                                                                                             |
| `target_unavailable` with `eval.target: local`                              | `torch`/`transformers` missing (exit 4), or the run has no checkpoint and `training.base_model` is not one (exit 2).                             | Install the `[train]` extra; confirm `work/runs/<run-id>/ckpt/config.json` exists, or point `training.base_model` at a checkpoint.                                                                        |
| `provider_consecutive_errors` with `eval.target: line`                      | The gateway accepted the key but could not be reached, or every request failed with the same provider error.                                     | Start the gateway, then `run --run-id <run-id> --from eval --to report`; the failed predictions stay in `work/eval/<run-id>/predictions.jsonl`.                                                           |
| `line_unavailable` (503)                                                    | The line is not `online`: vLLM missing, the worker died, or `ckpt_root` has no candidate.                                                        | `python3 -m pip install vllm`; read `last_error` in `/health`; check `ckpt_root` contains run directories with a nested `ckpt/`.                                                                          |
| `/v1/models` returns 401 `unauthorized`                                     | No key file, or a stale key after `--init-keys --apply` replaced the file.                                                                       | Send `Authorization: Bearer $DISTILL_INFER_KEY` with a key from the current `config/keys.json`; create the file with `distill-studio-gateway --init-keys`.                                                |
| `model_weights` warns in `doctor`                                           | `paths.models_dir/<preset>` is missing.                                                                                                          | `distill-studio models download-guide <preset>`, run one printed command from the project directory, or set `training.base_model`.                                                                        |
| `base model path does not exist` (from the trainer)                         | A relative `training.base_model` was resolved against the shell's working directory.                                                             | Use an absolute path, or run the CLI from the project directory.                                                                                                                                          |
| `ports` warns: service 8427 busy                                            | Another Studio (or another process) owns the port.                                                                                               | Stop it, or change `service.port` / pass `--port` to `serve`.                                                                                                                                             |
| `ports` warns: inference 8440 busy                                          | A gateway is already running, or another service took the port.                                                                                  | Reuse the running gateway, or change `inference.port` (and `--port` for `gateway`).                                                                                                                       |
| Supervisor exits: `Address already in use` on 8443                          | An older gateway still owns the supervisor control port.                                                                                         | Stop that process (`lsof -i :8443`), then start again. The wrapper does not forward `--control-port`; use `distill-studio-gateway` or `serve_gateway.sh --control-port N` if you truly need another port. |
| `error [invalid_value]: No data version is frozen yet` on `run`             | The project has no frozen data version.                                                                                                          | `distill-studio data freeze --name toy-v1 --source template:toy-nlu`, then `run` again.                                                                                                                   |
| `env_python_missing` / `env_pipeline_missing`                               | The CLI cannot find Python 3.10+, or that interpreter lacks the pipeline.                                                                        | Install both (Release wheels, or `pip install distill-studio-server distill-studio-pipeline`), or `export DISTILL_STUDIO_PYTHON=/path/to/venv/bin/python`.                                                |
| `env_server_missing` from `serve` / `gateway`                               | The server package is not installed for the selected interpreter.                                                                                | Install the Release wheel `./dist/distill_studio_server-0.1.2-py3-none-any.whl` (or `python3 -m pip install distill-studio-server` once published on PyPI).                                               |
| A run is slow and the step bar barely moves                                 | Micro batch 1 with a large `max_len`, or MPS.                                                                                                    | Raise `micro_batch` on CUDA, lower `max_len`, and expect a Mac to be slow.                                                                                                                                |

Exit codes are the same everywhere: `0` ok, `1` execution failure, `2`
config/usage error, `3` gate not passed, `4` environment gap.

## Where to go next

- `docs/CONFIG.md` — every `distill.yaml` key, type and default.
- `docs/ADAPTERS.md` — the training, inference, judge and script contracts.
- `docs/DEPLOY.md` — long-running services, Docker, CORS and upgrades.
- `docs/FAQ.md` — short answers by error code.
- `docs/HARNESSES.md`, `docs/MCP.md` — the agent surfaces in full.
- `presets/README.md` — model presets and their default recipes.
