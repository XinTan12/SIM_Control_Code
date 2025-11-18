# SIM控制程序使用的NI-DAQmx函数和类详解

本文档详细说明了 `sim_control_synchronized.py` 中使用的所有NI公司提供的nidaqmx库函数和类。

---

## 📦 导入的模块和类

### 1. 核心模块
```python
import nidaqmx
```
- **作用**: NI-DAQmx Python API的主模块
- **来自**: NI公司官方库
- **功能**: 提供所有DAQ操作的基础功能

---

## 🔧 使用的类 (Classes)

### 1. `nidaqmx.Task` 类
**文件位置**: `nidaqmx-python-1.3.0/src/handwritten/task/_task.py`

#### 在程序中的使用：

```python
# 第127行：创建数字输出任务
self.do_task = nidaqmx.Task("DO_Control_Task")

# 第144行：创建模拟输入任务
self.ai_task = nidaqmx.Task("AI_Monitor_Task")
```

#### 调用的方法：

| 方法 | 代码行 | 功能 | 参数说明 |
|------|--------|------|----------|
| `start()` | 264, 326, 364 | 启动任务执行 | 无参数 |
| `stop()` | 332, 401, 409 | 停止任务 | 无参数 |
| `close()` | 402, 410 | 关闭任务释放资源 | 无参数 |
| `wait_until_done()` | 329 | 等待任务完成 | `timeout=10.0` (秒) |
| `is_task_done()` | 262 | 检查任务是否完成 | 无参数，返回布尔值 |

#### 访问的属性：

| 属性 | 代码行 | 功能 |
|------|--------|------|
| `do_channels` | 131 | 数字输出通道集合 |
| `ai_channels` | 145 | 模拟输入通道集合 |
| `timing` | 137, 154, 309 | 时序配置对象 |
| `in_stream` | 259 | 输入流对象 |
| `out_stream` | 312 | 输出流对象 |

---

### 2. `DigitalMultiChannelWriter` 类
**文件位置**: `nidaqmx-python-1.3.0/nidaqmx/stream_writers.py`

#### 在程序中的使用：

```python
# 第312行：创建数字多通道写入器
writer = DigitalMultiChannelWriter(self.do_task.out_stream)

# 第320行：写入uint32格式的多采样点数据
writer.write_many_sample_port_uint32(waveform_uint32)
```

#### 功能说明：
- **作用**: 高性能数字输出写入器
- **优势**:
  - 直接使用NumPy数组，性能优化
  - 支持批量写入，减少函数调用开销
  - 硬件缓冲，确保时序精度

#### 使用的方法：

| 方法 | 功能 | 参数 |
|------|------|------|
| `write_many_sample_port_uint32()` | 写入多采样点的uint32数据 | `waveform_uint32`: np.ndarray(5, N) |

---

### 3. `AnalogSingleChannelReader` 类
**文件位置**: `nidaqmx-python-1.3.0/nidaqmx/stream_readers.py`

#### 在程序中的使用：

```python
# 第259行：创建模拟单通道读取器
reader = AnalogSingleChannelReader(self.ai_task.in_stream)

# 第272-276行：读取多个采样点
reader.read_many_sample(
    data=data,
    number_of_samples_per_channel=samples_to_read,
    timeout=0.1
)
```

#### 功能说明：
- **作用**: 高性能模拟输入读取器
- **优势**:
  - 预分配NumPy数组，避免内存分配开销
  - 支持高速连续读取
  - 配合硬件缓冲实现微秒级响应

#### 使用的方法：

| 方法 | 功能 | 参数 |
|------|------|------|
| `read_many_sample()` | 读取多个采样点到预分配数组 | `data`: np.ndarray<br>`number_of_samples_per_channel`: int<br>`timeout`: float |

---

## 📊 通道集合类 (Channel Collections)

### 1. `do_channels` - 数字输出通道集合
**类型**: `DOChannelCollection`
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/task/collections/_do_channel_collection.py`

#### 在程序中的使用：

```python
# 第131-134行：添加数字输出通道
self.do_task.do_channels.add_do_chan(
    lines=do_lines,                              # "Dev1/port0/line0:4"
    line_grouping=LineGrouping.CHAN_FOR_ALL_LINES
)
```

#### 方法详解：

**`add_do_chan()`**
- **功能**: 向任务添加数字输出通道
- **参数**:
  - `lines`: 物理线路名称（如 "Dev1/port0/line0:4"）
  - `line_grouping`: 线路分组方式

---

### 2. `ai_channels` - 模拟输入通道集合
**类型**: `AIChannelCollection`
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/task/collections/_ai_channel_collection.py`

#### 在程序中的使用：

```python
# 第145-151行：添加模拟输入电压通道
self.ai_task.ai_channels.add_ai_voltage_chan(
    physical_channel=f"{self.device_name}/ai0",
    terminal_config=TerminalConfiguration.RSE,
    min_val=0.0,
    max_val=10.0,
    units=VoltageUnits.VOLTS
)
```

#### 方法详解：

**`add_ai_voltage_chan()`**
- **功能**: 向任务添加模拟输入电压通道
- **参数**:
  - `physical_channel`: 物理通道名称（如 "Dev1/ai0"）
  - `terminal_config`: 端子配置（RSE/NRSE/DIFF）
  - `min_val`: 最小电压值
  - `max_val`: 最大电压值
  - `units`: 测量单位

---

## ⏱️ 时序配置对象 (Timing)

### `timing` 属性
**类型**: `Timing`
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/task/_timing.py`

#### 在程序中的使用：

```python
# 第137-141行：配置数字输出的硬件采样时钟
self.do_task.timing.cfg_samp_clk_timing(
    rate=self.sample_rate,                # 1000000 Hz (1 MHz)
    sample_mode=AcquisitionType.FINITE,   # 有限采样
    samps_per_chan=10000                  # 每通道采样点数
)

# 第154-158行：配置模拟输入的硬件采样时钟
self.ai_task.timing.cfg_samp_clk_timing(
    rate=self.sample_rate,                   # 1000000 Hz
    sample_mode=AcquisitionType.CONTINUOUS,  # 连续采样
    samps_per_chan=10000
)

# 第309行：动态修改采样点数
self.do_task.timing.samp_per_chan = total_samples
```

#### 方法详解：

**`cfg_samp_clk_timing()`**
- **功能**: 配置基于采样时钟的硬件定时
- **参数**:
  - `rate`: 采样率（Hz）
  - `sample_mode`: 采样模式（有限/连续）
  - `samps_per_chan`: 每通道采样点数
- **重要性**:
  - ⭐ 实现硬件定时的核心方法
  - ⭐ 确保微秒级时序精度
  - ⭐ 使用内部时基而非软件循环

#### 属性详解：

**`samp_per_chan`**
- **功能**: 动态设置/获取每通道采样点数
- **类型**: int
- **用途**: 根据实际波形长度调整缓冲区大小

---

## 🔢 常量枚举 (Constants)

### 从 `nidaqmx.constants` 导入的枚举

```python
from nidaqmx.constants import (
    AcquisitionType,         # 采集类型
    LineGrouping,            # 线路分组
    Edge,                    # 边沿类型
    TerminalConfiguration,   # 端子配置
    VoltageUnits,           # 电压单位
    Level                    # 电平类型
)
```

#### 1. `AcquisitionType` - 采集类型
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/constants.py`

| 使用位置 | 值 | 说明 |
|----------|-----|------|
| 第139行 | `FINITE` | 有限采样（指定数量后停止） |
| 第156行 | `CONTINUOUS` | 连续采样（持续运行） |

```python
# 数字输出使用有限采样（生成固定长度波形）
sample_mode=AcquisitionType.FINITE

# 模拟输入使用连续采样（持续监测相机就绪）
sample_mode=AcquisitionType.CONTINUOUS
```

---

#### 2. `LineGrouping` - 线路分组
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/constants.py`

| 使用位置 | 值 | 说明 |
|----------|-----|------|
| 第133行 | `CHAN_FOR_ALL_LINES` | 所有线路作为一个通道 |

```python
# 将5条数字输出线（line0-4）作为一个多位通道
line_grouping=LineGrouping.CHAN_FOR_ALL_LINES
```

**作用**：
- 简化多线路控制
- 支持位操作
- 提高写入效率

---

#### 3. `TerminalConfiguration` - 端子配置
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/constants.py`

| 使用位置 | 值 | 说明 |
|----------|-----|------|
| 第147行 | `RSE` | 参考单端模式 |

```python
# 使用参考单端模式读取相机就绪信号
terminal_config=TerminalConfiguration.RSE
```

**模式说明**：
- **RSE** (Referenced Single-Ended): 信号相对于设备地（共同接地）
- **NRSE** (Non-Referenced Single-Ended): 信号相对于浮地
- **DIFF** (Differential): 差分输入（两根信号线）

---

#### 4. `VoltageUnits` - 电压单位
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/constants.py`

| 使用位置 | 值 | 说明 |
|----------|-----|------|
| 第150行 | `VOLTS` | 伏特（V） |

```python
# 以伏特为单位测量电压
units=VoltageUnits.VOLTS
```

---

## 🚨 异常处理 (Exceptions)

### `nidaqmx.errors.DaqError`
**文件位置**: `nidaqmx-python-1.3.0/generated/nidaqmx/errors.py`

#### 在程序中的使用：

```python
# 第283-287行：捕获DAQ错误
except nidaqmx.errors.DaqError as e:
    if "timeout" not in str(e).lower():
        logger.error(f"读取AI错误: {e}")
        return False
```

**作用**：
- 捕获所有NI-DAQmx相关错误
- 区分超时错误和严重错误
- 提供详细的错误信息

---

## 📈 完整使用流程图

```
程序启动
    │
    ├─→ nidaqmx.Task() 创建任务
    │      │
    │      ├─→ task.do_channels.add_do_chan() 添加数字输出
    │      │
    │      ├─→ task.ai_channels.add_ai_voltage_chan() 添加模拟输入
    │      │
    │      └─→ task.timing.cfg_samp_clk_timing() 配置硬件时序
    │
    ├─→ task.start() 启动任务
    │
    ├─→ AnalogSingleChannelReader() 创建读取器
    │      │
    │      └─→ reader.read_many_sample() 读取数据
    │
    ├─→ DigitalMultiChannelWriter() 创建写入器
    │      │
    │      └─→ writer.write_many_sample_port_uint32() 写入波形
    │
    ├─→ task.wait_until_done() 等待完成
    │
    ├─→ task.stop() 停止任务
    │
    └─→ task.close() 关闭任务
```

---

## 📊 使用统计

### 按类别统计

| 类别 | 数量 | 说明 |
|------|------|------|
| 类 (Classes) | 3 | Task, DigitalMultiChannelWriter, AnalogSingleChannelReader |
| 通道集合 | 2 | do_channels, ai_channels |
| 时序方法 | 1 | cfg_samp_clk_timing() |
| 任务控制方法 | 5 | start(), stop(), close(), wait_until_done(), is_task_done() |
| 常量枚举 | 5 | AcquisitionType, LineGrouping, TerminalConfiguration, VoltageUnits, Level |
| 异常类 | 1 | DaqError |

### 按使用频率统计

| 函数/方法 | 调用次数 | 重要性 |
|-----------|----------|--------|
| `nidaqmx.Task()` | 2 | ⭐⭐⭐⭐⭐ |
| `cfg_samp_clk_timing()` | 2 | ⭐⭐⭐⭐⭐ |
| `start()` | 3 | ⭐⭐⭐⭐ |
| `stop()` | 3 | ⭐⭐⭐⭐ |
| `close()` | 2 | ⭐⭐⭐ |
| `add_do_chan()` | 1 | ⭐⭐⭐⭐⭐ |
| `add_ai_voltage_chan()` | 1 | ⭐⭐⭐⭐ |
| `write_many_sample_port_uint32()` | 1 | ⭐⭐⭐⭐⭐ |
| `read_many_sample()` | 循环调用 | ⭐⭐⭐⭐ |

---

## 🔍 核心技术要点

### 1. 硬件定时 vs 软件定时

**程序使用硬件定时**：
```python
# 配置硬件采样时钟
task.timing.cfg_samp_clk_timing(rate=1000000, ...)
```

**优势**：
- ✅ 微秒级精度（< 1μs抖动）
- ✅ 不受CPU负载影响
- ✅ 可预测的时序
- ✅ 硬件缓冲自动执行

### 2. 缓冲写入 vs 单点写入

**程序使用缓冲写入**：
```python
# 预生成整个波形
waveform = generate_loop_waveform()

# 一次性写入缓冲区
writer.write_many_sample_port_uint32(waveform)
```

**优势**：
- ✅ 减少函数调用开销
- ✅ 硬件自动播放波形
- ✅ 确保连续性
- ✅ 支持高速操作

### 3. NumPy数组集成

**程序使用NumPy数组**：
```python
# 使用NumPy创建波形
waveform = np.zeros((5, total_samples), dtype=np.uint8)

# 直接传递给写入器
writer.write_many_sample_port_uint32(waveform_uint32)
```

**优势**：
- ✅ 高性能数值计算
- ✅ 零拷贝数据传递
- ✅ 内存效率高
- ✅ 与科学计算生态集成

---

## 📚 相关文档

要深入了解这些函数和类，请查看：

1. **nidaqmx Python API官方文档**
   - https://nidaqmx-python.readthedocs.io/

2. **本项目的NI-DAQmx中文文档**
   - `README_NIDAQMX_CN.rst`

3. **NI-DAQmx用户手册**
   - https://www.ni.com/docs/en-US/bundle/ni-daqmx/

4. **源代码位置**
   - `nidaqmx-python-1.3.0/` 文件夹中的所有源文件

---

## 💡 总结

本程序**完全使用NI公司提供的标准API**，主要包括：

1. **核心类**: Task, DigitalMultiChannelWriter, AnalogSingleChannelReader
2. **通道配置**: add_do_chan(), add_ai_voltage_chan()
3. **硬件时序**: cfg_samp_clk_timing()
4. **数据读写**: write_many_sample_port_uint32(), read_many_sample()
5. **任务控制**: start(), stop(), close(), wait_until_done()

这些都是NI-DAQmx的**标准功能**，经过NI公司充分测试和优化，保证了：
- ✅ 稳定性和可靠性
- ✅ 跨平台兼容性
- ✅ 硬件抽象一致性
- ✅ 性能优化

---

**生成日期**: 2025-10-29
**作者**: Generated with Claude Code
