# 常用命令

以下命令在 TouchTrace 项目目录执行。

## 安装与模型

| 命令 | 用途 |
| --- | --- |
| `uv sync --no-dev` | 安装运行依赖 |
| `uv run --no-dev touchtrace doctor` | 查看环境与设备状态 |
| `uv run --no-dev touchtrace setup local-vision-model` | 下载本地视觉模型 |
| `uv run --no-dev touchtrace models key openai` | 配置 OpenAI API Key |
| `uv run --no-dev touchtrace models` | 查看模型 |
| `uv run --no-dev touchtrace models use "提供商/模型ID"` | 选择模型 |

## 硬件与校准

| 命令 | 用途 |
| --- | --- |
| `uv run --no-dev touchtrace flash` | 烧录控制板固件 |
| `uv run --no-dev touchtrace testdrive` | 测试电机与触控笔 |
| `uv run --no-dev touchtrace huawei` | 启动鸿蒙硬件校准 |
| `uv run --no-dev touchtrace huawei-camera` | 打开相机调整入口 |

## 任务执行

```powershell
uv run --no-dev touchtrace huawei-task "你的完整任务"
uv run --no-dev touchtrace huawei-task --max-steps 40 "你的完整任务"
uv run --no-dev touchtrace huawei-task --observe-only "描述当前界面"
uv run --no-dev touchtrace huawei-agent
```

## MCP 接入

鸿蒙硬件服务提供 MCP 接口，默认地址为 `http://127.0.0.1:8048/mcp`。外部 Agent 可以读取工具列表并调用相同的观察、触控和导航工具。

Python 连接示例见 [接入自己的 Agent](mcp.md)。

## 本地文档

双击项目根目录的 `Open-Docs.cmd` 打开文档站。修改中文 Markdown 后执行：

```powershell
uv run --no-dev python scripts/build_docs.py
```

生成的静态网页保存在 `docs/site/dist/`。
