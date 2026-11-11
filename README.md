# TouchTrace

The mechanical architecture and design approach of this project are based on [PhysiClaw](https://github.com/physiclaw/PhysiClaw).

**A benchmark-building platform for human-like phone use through physical interaction.**

[中文文档](docs/zh/index.md) · [Getting started](#getting-started) · [App Skills](docs/zh/skills.md) · [TODO](TODO.md)

TouchTrace combines natural-language tasks, visual reasoning, robotic touch to construct repeatable phone-use benchmarks on real devices. Researchers define what to do; the agent observes the screen, plans its actions and operates the phone with a stylus.

Build continuous experiments around browsing, searching, watching videos, listening to audio, shopping and navigation. Compose your own task checklists, reuse app-specific operation knowledge and compare task execution records. TouchTrace provides an experimental foundation for mobile-agent evaluation, interaction research and mobile-system analysis.

## Why physical touch?

During physical touch, coordinates, contact timing and movement traces are measurements made by the phone. Its touch sensor samples the contact and its input system interprets the movement before the app responds. Conventional ADB `input` commands supply software-generated events at a later stage of that process.

TouchTrace preserves the physical sensing process. Touch accuracy, sampling behavior, position variation and contact-detection latency become part of the experiment. Camera feedback closes the loop from actual contact to the resulting screen response.

Repeatable robotic actions and visual task planning turn browsing, selection, playback and app switching into continuous experiments on real devices. See [why we use physical touch](docs/zh/physical.md).

## How it works

TouchTrace follows an observation–action loop: capture the screen, interpret the current page, select an action and observe the result. When several actions can be planned together, it executes them as a sequence and observes once at the end.

```text
Open Taobao and browse the product list with two consecutive inertial swipes.
Open an audiobook, start playback, wait 60 seconds, then pause it.
Open Bilibili, choose a recommended video, play it and return to the list.
```

The checklist runner gives each task its own context and tool budget. A small shared state carries progress between tasks, while App Skills supply reusable page descriptions, operation paths and completion checks. The web interface displays execution messages and results as the list runs.

## What you can build

- **Natural-language phone tasks.** Run a complete instruction from the terminal or the web checklist.
- **Saved experiments.** Paste multiple tasks, edit their order and budgets, set execution time limits, and save separate checklists.
- **Continuous phone-use scenarios.** Compose browsing, search, media playback, content management and cross-app transitions into one experiment.
- **App Skills.** Describe an app's pages, common operations, branches and result criteria in Markdown.
- **Continuous touch sequences.** Batch taps and swipes with one observation at the end. Use the calibrated inertial swipe for vertical feeds.

## Getting started

Prepare the arm, stylus, USB camera, an MKS DLC32 V2.1 controller with a 12 V supply, and a phone mounted beneath the camera. The workflow below uses Windows and a HarmonyOS phone.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), download the project and open PowerShell in the project directory:

```powershell
uv sync --no-dev
uv run --no-dev touchtrace setup local-vision-model
uv run --no-dev touchtrace doctor
```

Configure a model with image understanding and tool calling. Enter your key at the prompt and select a model available to your account:

```powershell
uv run --no-dev touchtrace models key openai
uv run --no-dev touchtrace models
uv run --no-dev touchtrace models use "openai/YOUR_MODEL_ID"
```

Start the hardware service and complete the browser-based calibration:

```powershell
uv run --no-dev touchtrace huawei
```

The setup page opens at `http://127.0.0.1:8048/setup-huawei`. It guides you through camera alignment, screen mapping, stylus calibration and navigation setup. Keep this service running while using the agent.

Running `touchtrace huawei` again replaces the existing hardware service with the current project version, retaining saved configuration and calibration.

Open a second PowerShell window in the project directory and start the interactive test prompt:

```powershell
uv run --no-dev touchtrace huawei-task
```

Enter a natural-language task, follow the execution output, then enter another task. Type `q` to exit.

For the web interface:

```powershell
uv run --no-dev touchtrace huawei-agent
```

Visit `http://127.0.0.1:8059/`. Use **指令测试** to enter and run an instruction; **新一轮** clears that round's context. For multiple tasks, use **任务清单**, paste your tasks, save the checklist and click **开始清单**.

Read the [Chinese installation guide](docs/zh/install.md), [calibration guide](docs/zh/calibration.md) and [checklist guide](docs/zh/checklists.md) for the full workflow.

## App Skills and memory

App Skills for the Huawei task runner live in `src/touchtrace/agent/app_catalog_data/skills/<app-id>/SKILL.md`. A skill describes when to use an operation, how to recognize a page, how to reach the target and what the result looks like. Checklist items use `app_id` to load the corresponding skill into their context; the agent can also request an app's skill during execution.

Each checklist item maintains its own progress, recent observations and action history. The checklist shares a compact state between items. Within a long task, context compaction keeps recent interactions alongside the saved progress.

See [writing App Skills](docs/zh/skills.md) and [task memory](docs/zh/memory.md).

## Project layout

```text
src/touchtrace/    Agent, hardware service, tools and checklist interface
src/touchtrace/agent/app_catalog_data/skills/  App Skills for Huawei tasks
hardware/         Mechanical design and assembly resources
firmware/         Controller firmware configuration
scripts/          Collection and project utilities
docs/zh/          Chinese documentation source
docs/site/dist/   Browsable Chinese documentation site
```

Double-click `Open-Docs.cmd` to browse the Chinese documentation locally.

## License

[MIT](LICENSE).
