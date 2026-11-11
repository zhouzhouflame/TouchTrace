# 惯性滑动

`inertial_swipe` 用于商品、帖子等纵向列表的向上甩动。它在机械臂仍在移动时切断电磁铁，让触控笔抬起后页面继续滚动。

## 运动参数

起点位于屏幕比例 `(0.5, 0.82)`，沿屏幕中央向上移动。当前参数为：

| 阶段 | 行程 | 指令速度 |
| --- | --- | --- |
| 慢段 | 8 mm | 3000 mm/min |
| 中段 | 8 mm | 6000 mm/min |
| 快段 | 72 mm | 10000 mm/min |

总行程为 88 mm，在总行程 29.5 mm 处触发断电。机械臂继续完成剩余行程，为运动中抬笔保留空间。

## 调用工具

工具使用空参数对象：

```json
{"name": "inertial_swipe", "arguments": {}}
```

连续执行时使用 `sequence`：

```json
{
  "actions": [
    {"tool_name": "inertial_swipe", "arg": {}},
    {"tool_name": "inertial_swipe", "arg": {}}
  ]
}
```

也可以在任务中直接写：“在当前淘宝商品列表使用惯性滑动连续向上滑动两次，完成后结束。”

## 控制板配置

该动作使用 GPIO 32 驱动电磁铁，并通过实时主轴倍率进入零输出区间。控制板配置包含以下内容：

```yaml
PWM:
  tool_num: 0
  output_pin: gpio.32
  speed_map: 0=0% 100=0% 500=50% 750=75% 1000=100%
  off_on_alarm: true
  s0_with_disable: true

NoSpindle:
```

在设备自己的完整配置中合并这些设置，再在控制板选择该配置文件。项目参考文件为 `firmware/coil-off.experimental.yaml`。当前测试设备已经完成配置。

FluidNC 4.1.0 的初始化通过 `M6 T100`、`M6 T0` 切换输出通道完成。工具会在整批动作开始前核对配置并准备一次，动作结束后关闭电磁铁、恢复倍率。
