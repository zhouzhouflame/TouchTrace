# 安装软件

TouchTrace 的命令行入口是 `touchtrace`。在项目目录中使用 `uv run --no-dev touchtrace` 运行，各项依赖由 uv 管理。

## 1. 安装 uv

在 Windows PowerShell 中执行：

```powershell
irm https://astral.sh/uv/install.ps1 | iex
```

安装后打开新的 PowerShell 窗口，检查版本：

```powershell
uv --version
```

也可以从 [uv 官方发布页](https://github.com/astral-sh/uv/releases) 下载 Windows 压缩包，解压后将 `uv.exe` 所在目录加入 PATH。

## 2. 安装项目依赖

解压 TouchTrace，进入包含 `pyproject.toml` 的项目目录。例如：

```powershell
cd C:\Projects\TouchTrace
uv sync --no-dev
```

`uv sync` 按照 `uv.lock` 安装项目依赖，并创建 `.venv` 虚拟环境。`--no-dev` 安装运行项目所需的依赖。

## 3. 下载视觉模型

```powershell
uv run --no-dev touchtrace setup local-vision-model
```

本地视觉模型用于屏幕控件识别，文件保存在用户目录的 `.touchtrace/models/` 中。

## 4. 检查环境

```powershell
uv run --no-dev touchtrace --version
uv run --no-dev touchtrace doctor
```

健康检查显示软件版本、配置位置、视觉模型和硬件连接信息。接下来 [配置大模型](models.md)，并启动 [硬件校准](calibration.md)。

## 更新项目

停止正在运行的 TouchTrace 服务，更新项目文件后，在项目目录执行：

```powershell
uv sync --no-dev
```

然后重新启动硬件服务和任务清单。用户配置与校准数据保存在 `~/.touchtrace/`。
