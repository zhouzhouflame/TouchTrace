# 接入自己的 Agent

TouchTrace 硬件服务通过 MCP 提供观察、触控和导航工具。自己的 Agent 可以连接同一个硬件服务，读取工具定义并调用机械臂。

## 连接地址

启动 `touchtrace huawei` 并完成校准后，使用 Streamable HTTP 连接：

```text
http://127.0.0.1:8048/mcp
```

客户端先初始化会话，再调用 `tools/list` 获取工具名称、描述和参数结构。

## Python 读取工具列表

在项目目录创建 `list_phone_tools.py`：

```python
import asyncio

from touchtrace.agent.engine.mcp_tool import McpClient


async def main():
    async with McpClient("http://127.0.0.1:8048") as client:
        for tool in await client.list_tools():
            print(tool["name"], tool["input_schema"])


asyncio.run(main())
```

运行：

```powershell
uv run --no-dev python list_phone_tools.py
```

项目的 `McpClient` 接受服务根地址，并自动拼接 `/mcp`。

## 观察与动作

在已连接的会话中读取画面：

```python
blocks = await client.call_tool("peek", {})
```

返回内容按块组织：文字块使用 `type: text` 和 `text`，图像块使用 `type: image`、`mime_type` 和 Base64 编码的 `data`。将图像作为模型的视觉输入，再根据当前工具定义生成动作。

例如点击画面中央的小区域：

```python
blocks = await client.call_tool(
    "tap", {"bbox": [0.45, 0.45, 0.55, 0.55]}
)
```

`bbox` 按屏幕比例表达，顺序为左、上、右、下。更多参数见 [触控工具](tools.md)。

## 组织一次任务

1. 获取工具列表与手机能力。
2. 读取当前画面，将任务、相关 App Skill 和画面交给模型。
3. 执行模型选择的工具，将结果追加到本项上下文。
4. 根据新画面继续操作，直到满足任务完成条件。
5. 保存本项结果与需要传递给下一项的状态。

TouchTrace 的 `huawei-task` 已提供这套循环，也管理 `wait`、任务完成、App Skill 查询和任务记忆等运行器能力。直接接入 MCP 时，可以在自己的 Agent 中组织这些能力。
