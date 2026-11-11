# 系统架构

TouchTrace 将任务推理与设备控制组织为相互配合的模块。

## Agent 与任务清单

任务入口读取自然语言、模型配置和 App Skill，生成工具调用。清单运行器管理顺序、预算、时限、暂停和任务间共享状态。

相关代码位于 `src/touchtrace/agent/` 和 `src/touchtrace/taskboard/`。

## 硬件与观察服务

硬件服务管理机械臂、摄像头、校准映射和工具接口。触控动作转换为机械臂坐标，再通过串口发给 FluidNC。摄像头画面经屏幕映射与控件识别后交给模型。

相关代码位于 `src/touchtrace/core/`。服务默认使用 8048 端口，手机校准页面使用相邻的 8049 端口。

## 模型提供商

`src/touchtrace/provider/` 提供模型接口，将图片、文本和工具调用与具体服务连接。用户通过 `models` 命令设置提供商和模型。

## 数据与配置位置

| 路径 | 内容 |
| --- | --- |
| `~/.touchtrace/config.toml` | 模型与用户配置 |
| `~/.touchtrace/calibration/huawei/` | 鸿蒙校准数据 |
| `~/.touchtrace/models/` | 本地视觉模型 |
| `~/.touchtrace/log/huawei-tasks/` | 自然语言任务记录 |
| `src/touchtrace/agent/app_catalog_data/skills/` | 华为任务的 App Skills |
