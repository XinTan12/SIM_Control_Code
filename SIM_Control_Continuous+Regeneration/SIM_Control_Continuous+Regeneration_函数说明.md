# `SIM_Control_Continuous+Regeneration` 函数说明

> 本文件对时间驱动版脚本中的主要类、方法和关键常量做逐条说明，方便查阅和二次开发。

---

## 一、整体结构概览

脚本主体只有一个类和一个入口函数：

- `SIMControllerTimeDriven`：时间驱动、连续输出 + 再生模式的控制器类；
- `main()`：示例入口，用一组默认参数实例化控制器并运行。

---

## 二、类 `SIMControllerTimeDriven`

### 1. 端口与参数常量

```python
class SIMControllerTimeDriven:
    CAM_TRIGGER_LINE = 5
    LASER_405_LINE = 6
    LASER_488_LINE = 7
    LASER_561_LINE = 8
    LASER_647_LINE = 9
    SLM_ENABLE_LINE = 0
    SLM_TRIGGER_LINE = 1
    SLM_FINISH_LINE = 2

    LASER_405 = 405
    LASER_488 = 488
    LASER_561 = 561
    LASER_647 = 647

    DEFAULT_SAMPLE_RATE = 100_000
    DEFAULT_EXPOSURE_US = 100_000
    DEFAULT_FRAMES_PER_IMAGE = 9
    PRE_ENABLE_MS = 1.0
    TAIL_LOW_MS = 1.0
    PULSE_EDGE_US = 100
```

- `*_LINE`：表示 DO 端口的 bit 位置（line 号），与硬件接线一一对应。
- `LASER_*`：只是为了方便用波长标识激光，内部会映射到对应的 line。
- `DEFAULT_SAMPLE_RATE`：默认 DO 采样率（100 kHz）。
- `DEFAULT_EXPOSURE_US`：默认单帧曝光时间（100 ms）。
- `DEFAULT_FRAMES_PER_IMAGE`：默认每张图片 9 帧。
- `PRE_ENABLE_MS`：图片开始前 SLM Enable 预置时间（ms）。
- `TAIL_LOW_MS`：图片结束后全低尾段时间（ms）。
- `PULSE_EDGE_US`：SLM Trigger / Finish 脉冲宽度（us）。

---

### 2. 构造函数 `__init__`

```python
def __init__(
    self,
    device_name: str = "Dev2",
    exposure_time_us: float = DEFAULT_EXPOSURE_US,
    frames_per_image: int = DEFAULT_FRAMES_PER_IMAGE,
    num_images: int = 1,
    sample_rate: float = DEFAULT_SAMPLE_RATE,
    active_lasers: Optional[List[int]] = None,
):
    ...
```

**参数说明：**

- `device_name`：NI 设备名称（如 `Dev2`），需与 NI MAX 中一致。
- `exposure_time_us`：单帧曝光时间（单位：微秒）。
- `frames_per_image`：每张图片包含的帧数。
- `num_images`：计划输出的图片张数（用于计算目标运行时间、日志等）。
- `sample_rate`：DO 输出采样率（Hz），非正数时退回默认值。
- `active_lasers`：激光波长列表，例如 `[488, 561]`；`None` 表示只用 488nm。

**内部计算：**

- `self.exposure_samples`：曝光时间对应的采样点数；
- `self._tail_samples`：尾段 `TAIL_LOW_MS` 对应的采样点数；
- 同时初始化 `self.do_task`、`self._writer` 等为 `None`。

---

### 3. `_pack_waveform_to_port_uint16`

```python
@staticmethod
def _pack_waveform_to_port_uint16(waveform: np.ndarray) -> np.ndarray:
    """
    将按“行=DO线、列=采样点”的 0/1 波形矩阵打包成 16bit 端口掩码序列。
    ...
    """
```

**输入：**

- `waveform`：形状为 `(num_lines, num_samples)` 的 0/1 数组，每行是一根线的波形。

**功能：**

- 将每一列的若干 bit 组合成一个 `uint16` 数，即把 10 根线的电平打包为一个 16 bit 数字；
- 第 i 行被视作 DO 端口的 bit i（0→bit0，1→bit1，...）。

**输出：**

- 一维 `np.ndarray`，dtype 为 `uint16`，长度等于 `num_samples`；
- 可直接传给 `DigitalSingleChannelWriter.write_many_sample_port_uint16`。

---

### 4. `generate_frame_waveform`

```python
def generate_frame_waveform(self) -> np.ndarray:
    """
    生成“单帧图像”的 10 路数字波形（未打包，0/1 矩阵）。
    ...
    """
```

**功能：**

根据当前配置（曝光时间、激光选择等）生成单帧的时序波形，含 10 行（对应 10 根 DO 线）。

结构概览：

- 曝光段 `exposure_samples`：
  - `CAM_TRIGGER_LINE`：整段为高，用作相机曝光触发；
  - 对应 `active_lasers` 的 `LASER_*_LINE`：整段为高，控制激光打开。
- SLM 相关：
  - `SLM_ENABLE_LINE`：整帧（包括曝光和脉冲部分）都为高；
  - `SLM_TRIGGER_LINE`：前 `edge_samples`（由 `PULSE_EDGE_US` 换算）为高；
  - `SLM_FINISH_LINE`：在曝光段结束后的 `edge_samples` 为高。

**输出：**

- 形状为 `(10, total_samples)` 的 `np.uint8` 数组，只包含 0 和 1。

---

### 5. `_build_image_period_waveform`

```python
def _build_image_period_waveform(
    self, image_interval_ms: float
) -> tuple[np.ndarray, float, float]:
    """
    生成一个“单周期”波形，用于连续输出 + 再生模式。
    ...
    """
```

**参数：**

- `image_interval_ms`：两张图片“开始到开始”的目标时间间隔（ms）。

**周期结构：**

1. `PRE_ENABLE_MS` 预置段：只有 `SLM_ENABLE_LINE` 为高；
2. 每张图片内部：  
   `pre → (frame + 12ms gap) * (frames_per_image - 1) → frame → tail`
   - 每帧由 `generate_frame_waveform()` 生成；
   - 帧间 12 ms 段只有 `SLM_ENABLE_LINE` 为高；
   - 尾段 `TAIL_LOW_MS` 全低。
3. 图片结束后，为满足指定的“图片开始到开始间隔”，追加全低间隔 `gap_ms`。

**返回：**

- `period_wave`：单周期完整波形（图片内容 + 图片之间全低间隔）；
- `image_time_ms`：单张图片自身的周期用时（不含图片间隔）；
- `gap_ms`：为实现指定 `image_interval_ms` 而追加的全低间隔时间。

---

### 6. `run_acquisition_continuous`

```python
def run_acquisition_continuous(
    self, loop_start_spacing_ms: float = 2000.0
) -> bool:
    """
    连续输出采集：
    ...
    """
```

**参数：**

- `loop_start_spacing_ms`：用户希望的“图片开始到图片开始”的时间间隔（ms）。

**主要流程：**

1. **构造周期波形**
   - 调用 `_build_image_period_waveform(loop_start_spacing_ms)` 得到：
     - `period_wave`：单周期 0/1 波形矩阵；
     - `image_time_ms`：单张图片周期用时；
     - `gap_ms`：图片间隔全低时间。
   - 计算单周期样本数 `_image_period_samples` 和周期长度 `period_time_s`。

2. **创建并配置 DO 连续输出任务**
   - 新建 `nidaqmx.Task("DO_TimeDriven_Continuous")`；
   - 添加 DO 通道：`{device_name}/port0/line0:9`，`CHAN_FOR_ALL_LINES`；
   - 配置时钟：

     ```python
     self.do_task.timing.cfg_samp_clk_timing(
         rate=self.sample_rate,
         sample_mode=AcquisitionType.CONTINUOUS,
         samps_per_chan=self._image_period_samples,
     )
     ```

   - 尝试设置再生模式：`regen_mode = ALLOW_REGENERATION`；
   - 创建 `DigitalSingleChannelWriter`，写入打包后的 `period_wave`。

3. **按 num_images 预估每张图片的开始/结束时间**

   - `num_imgs = max(1, int(self.num_images))`；
   - `image_start_times_s[i] = i * start_to_start_ms / 1000`；
   - `image_end_times_s[i] = image_start_times_s[i] + image_time_ms / 1000`。

4. **启动任务并循环运行**

   - 记录 `t_start = time.perf_counter()`；
   - `self.do_task.start()`；
   - 在循环中不断计算 `elapsed = time.perf_counter() - t_start`。
   - 当 `elapsed` 超过某张图片的目标开始时间时，打印：

     ```text
     === 开始采集第 i/num_imgs 张图片（相对任务开始 xxx.xxx ms）===
     ```

   - 当 `elapsed` 超过某张图片的目标结束时间时，打印：

     ```text
     --- 结束采集第 i/num_imgs 张图片（相对任务开始 xxx.xxx ms）---
     ```

   - 当检测到“最后一张图片开始”时，记下实际开始时间 `last_start_elapsed_s`，并计算：

     ```python
     stop_at_elapsed_s = last_start_elapsed_s + image_time_ms/1000.0 + 0.012
     ```

     这里额外加 `12 ms` 作为保险，确保最后一帧数据完全输出。

5. **停止条件与安全上限**

   - 正常停止条件：`elapsed >= stop_at_elapsed_s`；
   - 安全上限：
     - 先按公式计算理论总时长：

       ```python
       total_time_ms = (num_imgs - 1) * start_to_start_ms + image_time_ms
       total_time_s = total_time_ms / 1000.0
       safety_limit_s = total_time_s * 1.2
       ```

     - 若由于某种原因没有检测到最后一张图片的开始，则在 `elapsed >= safety_limit_s` 时强制停止，并打印警告。

   - 循环中使用一个小 sleep 控制节奏，避免 CPU 忙等：

     ```python
     remaining = (
         min(stop_at_elapsed_s - elapsed, safety_limit_s - elapsed)
         if stop_at_elapsed_s is not None
         else safety_limit_s - elapsed
     )
     time.sleep(max(0.0, min(0.05, remaining)))
     ```

6. **结束与日志**

   - `self.do_task.stop()`；
   - 记录实际运行时长，并打印：

     ```text
     连续输出结束，实际运行时间 ≈ X.XXX s，目标图片数 = N，实际完成图片数 = M
     ```

   - 返回 `True` 表示运行流程结束（异常时在 `except` 中返回 `False`）。

---

### 7. `cleanup`

```python
def cleanup(self) -> None:
    try:
        if self.do_task:
            self.do_task.stop(); self.do_task.close()
    except Exception:
        pass
    self.do_task = None
    self._writer = None
    logger.info("清理完成")
```

**功能：**

- 安全停止并关闭 DO 任务；
- 将 `self.do_task` 和 `self._writer` 置为 `None`；
- 打印“清理完成”日志。

通常由上下文管理器或 `finally` 语句调用。

---

### 8. 上下文管理 `__enter__` / `__exit__`

```python
def __enter__(self):
    return self

def __exit__(self, exc_type, exc, tb):
    self.cleanup()
```

**用途：**

允许你使用：

```python
with SIMControllerTimeDriven(**cfg) as ctrl:
    ok = ctrl.run_acquisition_continuous(loop_start_spacing_ms=2000.0)
```

在 `with` 结束时，无论是否发生异常，都会自动调用 `cleanup()` 清理资源。

---

## 三、`main()` 函数

```python
def main() -> int:
    print("=== SIM 硬件同步控制（时间驱动版）===")
    print("说明：不使用相机 Ready/Counter，逐帧软件启动，接口与同步版接近。")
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
        print("运行结果：成功" if ok else "运行结果：失败")
        return 0 if ok else 1
```

**作用：**

- 提供一个可直接运行的示例：
  - 设备名 `Dev2`；
  - 曝光 100 ms；
  - 每张图片 9 帧；
  - 总共 3 张图片；
  - DO 采样率 100 kHz；
  - 图片起始间隔 2000 ms。

**入口：**

```python
if __name__ == "__main__":
    raise SystemExit(main())
```

这行保证你在命令行运行：

```bash
python SIM_Control_Continuous+Regeneration.py
```

时，会从 `main()` 开始执行。

---

## 四、小结

- 要改硬件接线：主要调整的是 `*_LINE` 常量；
- 要改激光组合：修改 `active_lasers`；
- 要改 SIM 帧数和图片张数：修改 `frames_per_image` 和 `num_images`；
- 要改图片间隔：修改 `run_acquisition_continuous(loop_start_spacing_ms=...)`；
- 所有时间相关逻辑都集中在：
  - `generate_frame_waveform`（单帧结构）；
  - `_build_image_period_waveform`（单张图片 + 间隔的周期结构）；
  - `run_acquisition_continuous`（多周期连续输出与日志、停止条件）。

如果你要做进一步的优化或迁移到其他项目，可以优先围绕这三个函数阅读和修改。
