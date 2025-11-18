# SIM 时间驱动连续输出控制脚本使用手册（超详细小白版）

> 适用脚本：`SIM_Control_Continuous+Regeneration`  
> 适用场景：使用 NI 数据采集卡（DAQ）控制相机、激光、SLM，按固定时间间隔连续采集多张 SIM 图片。

---

## 一、这段代码是做什么的？

这段代码做的事情可以简单理解为：

- 电脑通过 NI DAQ 板卡，按时间精确输出数字信号；
- 每一张 SIM 图片包含多帧（默认 9 帧），每帧包括：
  - 相机触发信号
  - 激光开关
  - SLM 的 Enable / Trigger / Finish 信号
- 多张图片之间的“开始到开始”时间间隔可以设置（例如 2000 ms）；
- 整个输出过程交给硬件连续播放，电脑只在开始和结束时出手，时间稳定、误差小。

你只需要：

- 配好环境（Python、驱动和依赖安装好）；
- 根据实际硬件修改少量参数（比如设备名、帧数、图片数等）；
- 运行 `sim_control_time_driven.py`，就能让 NI 卡帮你按时间播放整套波形。

---

## 二、环境和软件准备

这部分完全按步骤照做即可，不需要任何电脑基础。

### 1. 硬件准备

- 一台 Windows 电脑（推荐 Windows 10 或 11）。
- 一块 NI DAQ 设备（例如 Dev2），支持数字输出（DO），类似型号：
  - USB‑6343、USB‑6432、PCIe‑6321 等。
- 已经按如下方式连接好线缆（示意，实际接线以你现有系统为准）：
  - DO 端口上的 10 根线分别连到：
    - SLM Enable
    - SLM Trigger
    - SLM Finish
    - 相机触发
    - 各路激光的调制输入

> 如果你不确定线怎么接：请找之前搭建系统的人确认，不要自己乱改接线。

### 2. 安装 Python

1. 打开浏览器（例如 Edge / Chrome），在搜索框输入：`Python 下载`。
2. 进入 Python 官方网站：https://www.python.org/downloads/
3. 下载 **Windows 版 Python 3.9 或更高版本**。
4. 运行下载的安装程序：
   - 安装界面最下面**一定要勾选**：`Add Python to PATH`
   - 然后点击 `Install Now`。

安装完成后：

1. 按键盘 `Win + R`，输入 `cmd`，回车，打开黑色命令行窗口。
2. 在窗口里输入：

```bash
python --version
```

如果看到类似：

```text
Python 3.10.11
```

说明 Python 安装成功。

### 3. 安装 NI‑DAQmx 驱动

如果你的电脑之前已经装过 NI MAX / NI‑DAQmx，可以跳过本节。

1. 打开浏览器，访问：
   - https://www.ni.com/zh-cn/support/downloads/drivers/download.ni-daqmx.html
2. 选择适合你系统的版本（默认最新版即可）。
3. 下载后运行安装程序，一路下一步即可。
4. 安装完成后重启电脑。

验证安装：

- 点击开始菜单，搜索 `NI MAX`（Measurement & Automation Explorer）；
- 能打开 NI MAX，并在“设备与接口”里看到你的 DAQ 设备（例如 Dev2），说明驱动正常。

---

## 三、项目环境一键安装（推荐）

本项目已经为你准备好了“一键安装脚本”，非常适合小白用户。

### 1. 打开项目文件夹

1. 打开“文件资源管理器”（桌面上的“此电脑”）。
2. 依次进入：
   - `E:\SIM-Brillouin\code\control\SIM_Hardware_Control`
3. 你应该能看到以下文件（部分）：
   - `SIM_Control_Continuous+Regeneration.py`
   - `sim_control_synchronized.py`
   - `安装环境.bat`
   - `启动_配置示例.bat`
   - `requirements.txt`

### 2. 运行“安装环境.bat”

1. 在 `SIM_Hardware_Control` 这个文件夹里，找到 `安装环境.bat`。
2. 用鼠标**双击** `安装环境.bat`。
3. 会弹出一个黑色窗口，依次自动执行：
   - 检查是否安装了 Python；
   - 创建名为 `venv` 的虚拟环境；
   - 激活虚拟环境；
   - 升级 `pip`；
   - 根据 `requirements.txt` 安装依赖（包括 `nidaqmx`、`numpy` 等）。

> 全程只需要等待，看到“安装完成”字样即可。

如果脚本提示没有安装 Python 或网络问题，请按提示处理后重新双击运行。

### 3. 安装 NI‑DAQmx 驱动（如未安装）

在 `安装环境.bat` 结束后，窗口里会提示下一步可以执行：

```bash
python -m nidaqmx installdriver
```

你也可以：

1. 在同一个黑色窗口中直接输入：

```bash
python -m nidaqmx installdriver
```

2. 按回车，按提示完成驱动安装（本质上还是调用 NI 官方安装程序）。

---

## 四、如何运行时间驱动版脚本

### 1. 激活虚拟环境

以后每次使用前，都建议这么做：

1. 打开命令行：
   - 按 `Win + R`，输入 `cmd`，回车。
2. 进入项目目录：

```bash
cd E:\SIM-Brillouin\code\control\SIM_Hardware_Control
```

3. 激活虚拟环境：

```bash
venv\Scripts\activate
```

成功后你会看到命令行前面出现：

```text
(venv) E:\SIM-Brillouin\code\control\SIM_Hardware_Control>
```

### 2. 运行时间驱动版脚本

在激活后的命令行里输入：

```bash
python SIM_Control_Continuous+Regeneration.py
```

运行时你会看到：

- 终端打印脚本说明；
- 日志中显示每张图片的开始时间和结束时间；
- 最后显示“运行结果：成功”或“失败”。

如果失败，可以先检查：

- NI 设备名称是否正确（默认是 `Dev2`，见脚本里的 `cfg`）；
- 是否有其他程序占用同一块 NI 设备；
- 线缆连接是否正常。

---

## 五、如何修改采集参数

在 `SIM_Control_Continuous+Regeneration.py` 末尾有一个示例配置：

```python
cfg = dict(
    device_name='Dev2',
    exposure_time_us=100000,
    frames_per_image=9,
    num_images=3,
    sample_rate=100000,
    active_lasers=None,
)
with SIMControllerTimeDriven(**cfg) as ctrl:
    ok = ctrl.run_acquisition_continuous(loop_start_spacing_ms=2000.0)
```

你可以根据需要修改：

- `device_name`：NI MAX 中显示的设备名（例如 `Dev1` / `Dev2`）；
- `exposure_time_us`：每帧曝光时间（微秒），例如 `100000` = 100 ms；
- `frames_per_image`：每张图片包含的帧数（通常 SIM 为 9 帧）；
- `num_images`：一次运行要采集多少张图片；
- `sample_rate`：数字输出采样率（Hz），通常保持 100000 即可；
- `active_lasers`：使用的激光波长列表，例如 `[488, 561]`；`None` 表示默认 488nm；
- `loop_start_spacing_ms`：两张图片“开始到开始”的时间间隔（毫秒），例如 2000 ms。

> 修改后记得保存文件，再重新运行脚本。

---

## 六、遇到问题怎么办？

1. **提示找不到 `nidaqmx` 模块**  
   → 说明虚拟环境未激活或依赖未安装。  
   → 重新执行：

   ```bash
   cd E:\SIM-Brillouin\code\control\SIM_Hardware_Control
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **提示找不到设备 `Dev2`**  
   → 打开 NI MAX，确认设备真实名称；  
   → 修改脚本中的 `device_name` 为实际设备名。

3. **相机帧数不等于预期（例如少一帧）**  
   - 通常是相机端丢帧或首帧被当作预热帧；  
   - 可以适当增加图片间隔时间，或在相机端增加缓冲时间；  
   - 也可以把 `num_images` 设为“实际需要张数 + 1”，丢弃第一张作为预热。

如有更复杂问题，可以配合以下文件一起查看：

- `环境配置指南.md`：更完整的环境说明；
- `快速开始指南.md`：同步控制版的整体说明；
- `SIM_Control_Continuous+Regeneration_函数说明.md`：本脚本函数级详细说明。

---

## 七、快速复习：每次使用的最少步骤

1. 打开命令行（`Win + R` → `cmd`）。  
2. 进入项目目录：

```bash
cd E:\SIM-Brillouin\code\control\SIM_Hardware_Control
```

3. 激活虚拟环境：

```bash
venv\Scripts\activate
```

4. 运行时间驱动脚本：

```bash
python SIM_Control_Continuous+Regeneration.py
```

只要这四步走通，你就已经能够使用时间驱动版 SIM 控制脚本了。
