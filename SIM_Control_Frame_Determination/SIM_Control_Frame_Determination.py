# -*- coding: utf-8 -*-
"""
SIM 硬件同步控制（USB-6423 + Hamamatsu Fusion BT）

方案：
- DO 生成一帧的曝光+SLM+激光波形（单帧 <= 8191 samples）。
- 相机 Capture Mode = External Level Trigger。
- Trigger Ready (3.3V) 从 OUT2（SMA）接到 USB-6423 的 PFI4 / P0.4 / pin30。
- ctr0 计数 PFI4 上的上升沿：
    * 第 1 帧：不等 Ready，直接播放 DO 波形（首帧触发）。
    * 第 2~N 帧：每次等待 Ready 上升沿，再播放下一帧。

优化：
- DO 任务 timing + 写波形 只做一次。
- 每帧只执行：start() → wait_until_done() → stop()。
- 额外加入 timing 日志：DO 开始→结束耗时、Ready→DO 的硬件延迟。
"""

import re
import time
import logging
import numpy as np

import nidaqmx
from nidaqmx.constants import (
    AcquisitionType,
    LineGrouping,
    Edge,
    CountDirection,
    RegenerationMode,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class SIMController:
    ONBOARD_MEM = 8191  # USB-6423 DO 板载每通道最大 samples

    # ---- DO 物理线配置（port0/lineX）----
    SLM_ENABLE_LINE  = 0
    SLM_TRIGGER_LINE = 1
    SLM_FINISH_LINE  = 2
    CAM_TRIGGER_LINE = 5
    LASER_405_LINE   = 6
    LASER_488_LINE   = 7
    LASER_561_LINE   = 8
    LASER_647_LINE   = 9

    # 激光常量
    LASER_405 = 405
    LASER_488 = 488
    LASER_561 = 561
    LASER_647 = 647

    # 默认配置
    DEFAULT_SAMPLE_RATE = 100_000
    DEFAULT_TRIGGER_SOURCE = "/Dev2/PFI4"
    DEFAULT_COUNTER_CHANNEL = "ctr0"
    DEFAULT_EXPOSURE_US = 100_000
    DEFAULT_FRAMES = 9
    DEFAULT_IMAGES = 1
    PULSE_EDGE_US = 100
    TAIL_LOW_MS = 1.0

    def __init__(
        self,
        device_name="Dev2",
        exposure_time_us=DEFAULT_EXPOSURE_US,
        frames_per_loop=DEFAULT_FRAMES,
        num_loops=DEFAULT_IMAGES,
        sample_rate=DEFAULT_SAMPLE_RATE,
        active_lasers=None,
        digital_trigger_source=None,
    ):
        self.device_name = device_name
        self.exposure_time_us = int(exposure_time_us)
        self.frames_per_loop = int(frames_per_loop)
        self.num_loops = int(num_loops)

        self.active_lasers = active_lasers or [self.LASER_488]
        self.laser_line_map = {
            self.LASER_405: self.LASER_405_LINE,
            self.LASER_488: self.LASER_488_LINE,
            self.LASER_561: self.LASER_561_LINE,
            self.LASER_647: self.LASER_647_LINE,
        }

        self.digital_trigger_source = digital_trigger_source or self.DEFAULT_TRIGGER_SOURCE

        # 先根据板载缓存限制调整“期望采样率”；真实采样率以后以硬件返回值为准
        self.sample_rate = self._adjust_sample_rate(sample_rate)
        self._update_timing_params()

        logger.info(
            f"曝光 {self.exposure_time_us} us, 采样率 {self.sample_rate} Hz → "
            f"帧长 {self._frame_total_samples} samples (曝光 {self.exposure_samples} + 脉冲 {self.edge_samples})"
        )

        self.do_task = None
        self.counter_task = None

        self._frame_bool = None
        self._frame_samples = None

        # timing 记录
        self._time_ready_edge = None
        self._time_do_start = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.cleanup()

    # ======================================================================
    def _adjust_sample_rate(self, desired_rate: int) -> int:
        us_total = self.exposure_time_us + self.PULSE_EDGE_US
        max_rate = int(self.ONBOARD_MEM * 1e6 / us_total)
        if desired_rate > max_rate:
            logger.warning(
                f"⚠ 单帧 DO 波形（曝光+脉冲）超板载上限 {self.ONBOARD_MEM} samples，"
                f"采样率从 {desired_rate} Hz 自动降为 {max_rate} Hz"
            )
            return max_rate
        return desired_rate

    def _update_timing_params(self) -> None:
        """根据当前 sample_rate 重新计算曝光/脉冲采样点数等参数。"""
        self.exposure_samples = int(self.exposure_time_us / (1e6 / self.sample_rate))
        self.edge_samples = max(1, int((self.PULSE_EDGE_US / 1e6) * self.sample_rate))
        self._frame_total_samples = self.exposure_samples + self.edge_samples
        self._tail_samples = max(1, int((self.TAIL_LOW_MS / 1000.0) * self.sample_rate))

    # ======================================================================
    def _parse_pfi_number(self, path: str) -> int:
        m = re.search(r"PFI(\d+)$", path)
        if not m:
            raise ValueError(f"无法解析 PFI 编号：{path}")
        return int(m.group(1))

    def _channel_lines_order(self):
        return [
            self.SLM_ENABLE_LINE,
            self.SLM_TRIGGER_LINE,
            self.SLM_FINISH_LINE,
            self.CAM_TRIGGER_LINE,
            self.LASER_405_LINE,
            self.LASER_488_LINE,
            self.LASER_561_LINE,
            self.LASER_647_LINE,
        ]

    # ======================================================================
    def generate_frame_waveform_bool(self) -> np.ndarray:
        order = self._channel_lines_order()
        n_lines = len(order)

        trigger_high = self.exposure_samples
        edge_samples = self.edge_samples
        total = trigger_high + edge_samples

        w = np.zeros((n_lines, total), dtype=np.bool_)
        idx = {line: i for i, line in enumerate(order)}

        # 相机曝光触发
        w[idx[self.CAM_TRIGGER_LINE], :trigger_high] = True

        # 激光
        for wl in self.active_lasers:
            line = self.laser_line_map.get(wl)
            if line is not None:
                w[idx[line], :trigger_high] = True

        # SLM enable 整帧高
        w[idx[self.SLM_ENABLE_LINE], :] = True

        # SLM trigger 脉冲
        w[idx[self.SLM_TRIGGER_LINE], :edge_samples] = True

        # SLM finish 脉冲
        w[idx[self.SLM_FINISH_LINE], trigger_high:trigger_high + edge_samples] = True

        return w

    # ======================================================================
    # 配置 DO 任务（仅一次性配置 timing + 写波形）
    # ======================================================================
    def setup_tasks(self):
        line_list = self._channel_lines_order()
        line_str = ",".join(f"{self.device_name}/port0/line{ln}" for ln in line_list)

        self.do_task = nidaqmx.Task("DO_Control_Task")
        self.do_task.do_channels.add_do_chan(
            line_str, line_grouping=LineGrouping.CHAN_PER_LINE
        )

        # 允许板载缓存再生（后续每帧只需 start/stop）
        try:
            self.do_task.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
        except Exception:
            pass

        # 先用期望采样率配置一个占位 timing，让 NI-DAQmx 反馈真实采样率
        self.do_task.timing.cfg_samp_clk_timing(
            rate=self.sample_rate,
            source="OnboardClock",
            sample_mode=AcquisitionType.FINITE,
            samps_per_chan=2,
        )
        actual_rate = self.do_task.timing.samp_clk_rate
        if abs(actual_rate - self.sample_rate) > 1:
            logger.warning(
                f"⚠ DO 采样率被 NI-DAQmx 强制为 {actual_rate:.3f} Hz（请求 {self.sample_rate:.3f} Hz）"
            )
            self.sample_rate = actual_rate
            self._update_timing_params()

        # 基于“真实采样率”生成一帧波形
        self._frame_bool = self.generate_frame_waveform_bool()
        self._frame_samples = self._frame_bool.shape[1]

        logger.info(
            f"DO 帧样本数 = {self._frame_samples}（板载上限 {self.ONBOARD_MEM}）"
        )

        # 用最终采样率和样本数重新配置 timing
        self.do_task.timing.cfg_samp_clk_timing(
            rate=self.sample_rate,
            source="OnboardClock",
            sample_mode=AcquisitionType.FINITE,
            samps_per_chan=self._frame_samples,
        )

        # 写入一帧波形到板载内存
        self.do_task.write(self._frame_bool.tolist(), auto_start=False)

        logger.info(
            "DO 任务已完成 timing 配置与波形写入（后续每帧只需 start/stop）"
        )

    # ======================================================================
    # 启动计数器任务，持续计数 Trigger Ready 上升沿
    # ======================================================================
    def _start_counter_task(self):
        trig_src = self.digital_trigger_source

        self.counter_task = nidaqmx.Task("CounterTask")
        ci = self.counter_task.ci_channels.add_ci_count_edges_chan(
            f"{self.device_name}/{self.DEFAULT_COUNTER_CHANNEL}",
            edge=Edge.RISING,
            initial_count=0,
            count_direction=CountDirection.COUNT_UP,
        )
        ci.ci_count_edges_term = trig_src

        self.counter_task.start()
        base = self.counter_task.read()

        logger.info(f"计数器启动，当前 PFI 计数基准 = {base}")
        return base

    # ======================================================================
    # 等待 Ready 上升沿（检测计数增加 1）
    # ======================================================================
    def _wait_one_ready_edge(self, base_count: float, timeout_s: float) -> float:
        t0 = time.perf_counter()
        while True:
            cnt = self.counter_task.read()

            if cnt >= base_count + 1:
                t_ready = time.perf_counter()
                self._time_ready_edge = t_ready

                logger.info(
                    f"检测到 Ready 上升沿：计数从 {base_count} → {cnt} "
                    f"（轮询耗时 {1000*(t_ready-t0):.2f} ms）"
                )
                return cnt

            if time.perf_counter() - t0 > timeout_s:
                raise TimeoutError(
                    f"在 {timeout_s:.2f}s 内未检测到新的 Ready 上升沿 "
                    f"(当前计数 {cnt}，期望 ≥ {base_count+1})"
                )

            time.sleep(0.0005)  # 0.5 ms 轮询，实现更小延迟

    # ======================================================================
    # 播一帧 DO 波形（单纯 start → wait → stop，不重写数据）
    # ======================================================================
    def _play_one_frame(self, timeout_s: float):
        # 细分 start / wait / stop 的耗时，方便判断瓶颈在哪
        t0 = time.perf_counter()
        self._time_do_start = t0

        # 如果存在 Ready→DO 的间隔
        if self._time_ready_edge is not None:
            delta = (t0 - self._time_ready_edge) * 1000
            logger.info(f"硬件触发延迟：从 Ready 上升沿到 DO.start() 调用前 = {delta:.3f} ms")

        # start
        t_start_call = time.perf_counter()
        self.do_task.start()
        t_after_start = time.perf_counter()

        # wait_until_done（硬件实际播放时长应主要体现在这里）
        self.do_task.wait_until_done(timeout=timeout_s)
        t_after_wait = time.perf_counter()

        # stop
        self.do_task.stop()
        t_after_stop = time.perf_counter()

        t_start_overhead = (t_after_start - t_start_call) * 1000.0
        t_wait = (t_after_wait - t_after_start) * 1000.0
        t_stop_overhead = (t_after_stop - t_after_wait) * 1000.0
        t_total = (t_after_stop - t0) * 1000.0
        t_theory = 1000.0 * self._frame_samples / self.sample_rate

        logger.info(
            "DO 调用耗时分解：start={:.3f} ms, wait={:.3f} ms, stop={:.3f} ms, 总计={:.3f} ms (理论 {:.3f} ms)".format(
                t_start_overhead,
                t_wait,
                t_stop_overhead,
                t_total,
                t_theory,
            )
        )

    # ======================================================================
    # 执行一张图片（含多帧）
    # ======================================================================
    def execute_single_loop(self) -> bool:
        try:
            base = self._start_counter_task()

            per_frame_timeout = 0.3  # 每帧最大等待时间

            t_prev_frame_end = time.perf_counter()

            for i in range(self.frames_per_loop):
                logger.info(f"--- 准备输出第 {i+1}/{self.frames_per_loop} 帧 ---")

                # ========== 输出间隔（上一帧结束 -> 当前帧开始）==========
                t_now = time.perf_counter()
                if i > 0:
                    logger.info(
                        f"上一帧结束到当前帧准备的时间间隔：{(t_now - t_prev_frame_end)*1000:.3f} ms"
                    )

                # 第一帧不等 Ready（触发相机进入真正运行状态）
                if i == 0:
                    self._time_ready_edge = None
                    logger.info("首帧：不等待 Ready，直接输出 DO 波形")
                else:
                    # ========== 等待 Ready 上升沿 ==========
                    base = self._wait_one_ready_edge(base, timeout_s=per_frame_timeout)

                # ========== 播放 DO 波形 ==========
                self._play_one_frame(timeout_s=per_frame_timeout)

                t_prev_frame_end = time.perf_counter()

            # ==================================================================
            # 每张图片结束后，把所有 DO 线归零（为了安全）
            # ==================================================================
            n_lines = len(self._channel_lines_order())
            zeros = np.zeros((n_lines, self._tail_samples), dtype=np.bool_)
            self.do_task.stop()

            self.do_task.timing.cfg_samp_clk_timing(
                rate=self.sample_rate,
                source="OnboardClock",
                sample_mode=AcquisitionType.FINITE,
                samps_per_chan=self._tail_samples,
            )
            try:
                self.do_task.triggers.start_trigger.disable_start_trig()
            except Exception:
                pass

            self.do_task.write(zeros.tolist(), auto_start=True)
            self.do_task.wait_until_done(timeout=1.0)
            self.do_task.stop()

            # ==================================================================
            # 计数器关闭
            # ==================================================================
            self.counter_task.stop()
            self.counter_task.close()
            self.counter_task = None

            return True

        except Exception as e:
            logger.error(f"执行单张图片失败: {e}")
            try:
                if self.counter_task:
                    self.counter_task.stop()
                    self.counter_task.close()
            except Exception:
                pass
            self.counter_task = None
            return False

    # ======================================================================
    # 多张图片循环运行
    # ======================================================================
    def run_acquisition(self, loop_start_spacing_ms=2000.0) -> bool:
        logger.info(f"开始采集 {self.num_loops} 张，每张 {self.frames_per_loop} 帧")

        try:
            self.setup_tasks()

            for i in range(self.num_loops):
                logger.info(f"=== 采集第 {i+1}/{self.num_loops} 张 ===")
                ok = self.execute_single_loop()
                if not ok:
                    logger.error(f"第 {i+1} 张失败")
                    return False

                logger.info(f"第 {i+1} 张完成")

                if i < self.num_loops - 1:
                    time.sleep(loop_start_spacing_ms / 1000.0)

            return True

        finally:
            self.cleanup()

    # ======================================================================
    # 清理全部任务
    # ======================================================================
    def cleanup(self):
        logger.info("清理任务…")
        try:
            if self.do_task:
                self.do_task.stop()
                self.do_task.close()
        except Exception:
            pass

        self.do_task = None
        logger.info("清理完成")

def main():
    cfg = dict(
        device_name="Dev2",

        # ===== 相机曝光 =====
        exposure_time_us=100_000,          # 100 ms 曝光

        # ===== SIM 结构光 =====
        frames_per_loop=9,                 # 每张 9 帧
        num_loops=1,                       # 采一张即可

        # ===== DO 波形采样率 =====
        # 会自动下降到 ≤ 8191 samples，以适应 USB-6423 板载缓存
        sample_rate=100_000,

        # ===== 相机 READY 输入（外触发）=====
        digital_trigger_source="/Dev2/PFI4",

        # ===== 激光波长 =====
        active_lasers=[SIMController.LASER_488],
    )

    with SIMController(**cfg) as ctrl:
        ok = ctrl.run_acquisition()
        print("运行结果：成功" if ok else "运行结果：失败")


if __name__ == "__main__":
    raise SystemExit(main())
