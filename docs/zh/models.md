# 配置大模型

TouchTrace 使用支持图像理解和工具调用的模型。模型读取摄像头画面和任务文本，通过工具选择下一步操作。

## 添加 API Key

以 OpenAI 为例：

```powershell
uv run --no-dev touchtrace models key openai
```

按照提示输入 API Key。使用 Qwen 时，将提供商名称换成 `qwen`：

```powershell
uv run --no-dev touchtrace models key qwen
```

## 选择模型

查看模型列表：

```powershell
uv run --no-dev touchtrace models
```

模型引用采用 `提供商/模型ID` 的格式。将下面的 `YOUR_MODEL_ID` 替换为账号可调用的模型 ID：

```powershell
uv run --no-dev touchtrace models use "openai/YOUR_MODEL_ID"
```

## 配置接口地址

用户配置文件位于 `~/.touchtrace/config.toml`。指定服务地址时，使用对应提供商的 `base_url` 配置，例如：

```toml
[providers.openai]
base_url = "https://api.openai.com/v1"
```

## 开始使用

完成 [硬件校准](calibration.md) 后，运行 [第一个任务](first-task.md)。命令行会显示所选模型，以及模型请求的工具、参数和执行结果。
