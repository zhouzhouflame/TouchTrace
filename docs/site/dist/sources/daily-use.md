# 日常启动与重启

完成安装和校准后，在项目目录打开 PowerShell，启动硬件服务，再选择终端任务或网页清单。

## 启动硬件服务

```powershell
uv run --no-dev touchtrace huawei
```

打开 `http://127.0.0.1:8048/setup-huawei`，按照页面确认硬件和校准状态。保持这个终端运行。

重复执行此命令会自动替换旧硬件服务：旧实例退出并释放相机、串口后，新实例使用当前项目代码启动。以下命令可以查看本地视觉模型与已保存的校准状态：

```powershell
uv run --no-dev touchtrace status
```

只想打开已有服务时，直接访问校准网页。服务通过单实例锁统一管理相机、机械臂和校准状态。

## 选择任务入口

另外打开一个 PowerShell 窗口，进入同一个项目目录。

打开终端测试端：

```powershell
uv run --no-dev touchtrace huawei-task
```

输入自然语言任务，执行结束后继续输入下一条；输入 `q` 退出。

打开网页端：

```powershell
uv run --no-dev touchtrace huawei-agent
```

打开 `http://127.0.0.1:8059/`，在「指令测试」中输入任务并执行，或在「任务清单」中输入、保存多条任务，再点击「开始清单」。页面显示模型消息、工具调用和执行结果。

| 窗口 | 内容 | 使用期间 |
| --- | --- | --- |
| 硬件服务终端 | `touchtrace huawei` | 保持运行 |
| 任务终端 | `touchtrace huawei-task` 或 `touchtrace huawei-agent` | 执行任务或提供清单网页 |
| 浏览器 | 校准页、清单页 | 查看画面、编辑任务、查看结果 |

## 调整相机

手机或相机位置改变后，打开相机调整入口：

```powershell
uv run --no-dev touchtrace huawei-camera
```

对齐画面中的水平、垂直参考线，核对屏幕边缘，再完成页面要求的映射确认。步骤见 [相机调整](camera.md)。

## 重启服务

重新执行以下命令，即可用当前项目版本替换旧硬件服务：

```powershell
uv run --no-dev touchtrace huawei
```

直接使用 `server` 命令时，添加 `--replace`：

```powershell
uv run --no-dev touchtrace server --no-runtime --replace --port 8048
```

替换会结束旧服务的连接，已保存的配置与校准数据继续保留。

修改任务清单网页或运行器代码后，也在 `huawei-agent` 所在终端按 `Ctrl+C`，重新运行该命令并刷新网页。更新安装依赖时，在服务退出后执行 `uv sync --no-dev`。

## 完成一轮实验

1. 启动硬件服务，确认校准就绪。
2. 打开任务清单，导入 [混合使用示例](downloads/mixed-starter.json)。
3. 按手机已安装的应用调整任务，设置预算与时限，保存清单。
4. 点击“开始清单”，查看每项的执行消息和结果。
5. 本轮结束后导出清单结果。

任务执行记录保存模型指令、工具反馈和最终结果。
