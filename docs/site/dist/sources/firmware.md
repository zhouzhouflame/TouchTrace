# 固件与硬件测试

TouchTrace 通过 FluidNC 固件与 MKS DLC32 V2.1 控制板通信。电脑发送 G-code 控制 XY 运动和电磁铁，实现触控笔的位置移动与落笔抬笔。

## 烧录

用 USB 数据线连接控制板与电脑，接通 12 V 电源，在项目目录运行：

```powershell
uv run --no-dev touchtrace flash
```

按终端提示选择控制板端口并完成烧录。项目的固件配置位于 `firmware/`。

## 测试电机与电磁铁

连接两个电机和电磁铁后执行：

```powershell
uv run --no-dev touchtrace testdrive
```

观察两个方向的移动以及触控笔抬起、落下的动作，确认机械连接后进入网页校准。

## 惯性滑动配置

惯性滑动使用运动中断电抬笔的方式。对应控制板配置包括零输出区间和输出通道切换，参数与配置说明见 [惯性滑动](inertial-swipe.md)。
