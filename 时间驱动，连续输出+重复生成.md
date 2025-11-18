#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SIM 硬件控制（时间驱动版，连续输出 + 重复生成，UTF-8）

说明：本文件实现一个“时间驱动、连续输出”的 DO 控制器：
- 单 DO 任务（端口位掩码写，连续输出 + 重复生成（Continuous + Regeneration））
- 一张图片包含 N 帧：每帧内部由 generate_frame_waveform 决定曝光/激光/SLM 时序
- 图片内部：前置 PRE_ENABLE_MS 仅 SLM Enable 为高，每帧之间插入 12 ms 间隔（仅 Enable 高），末尾追加 TAIL_LOW_MS 全低
- 多张图片：以“单张图片 + 图片间隔”作为周期波形，连续输出，loop_start_spacing_ms 表示“图片开始到图片开始”的目标时间间隔
"""

import time
import logging
from typing import Optional, List

import numpy as np
import nidaqmx
from nidaqmx.constants import AcquisitionType, LineGrouping, RegenerationMode
from nidaqmx.stream_writers import DigitalSingleChannelWriter


logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class SIMControllerTimeDriven:
    # 端口映射
    CAM_TRIGGER_LINE = 5
    LASER_405_LINE = 6
    LASER_488_LINE = 7
    LASER_561_LINE = 8
    LASER_647_LINE = 9
    SLM_ENABLE_LINE = 0
    SLM_TRIGGER_LINE = 1
    SLM_FINISH_LINE = 2

    # 激光常量
    LASER_405 = 405
    LASER_488 = 488
    LASER_561 = 561
    LASER_647 = 647

    # 参数常量
    DEFAULT_SAMPLE_RATE = 100_000
    DEFAULT_EXPOSURE_US = 100_000
    DEFAULT_FRAMES_PER_IMAGE = 9
    PRE_ENABLE_MS = 1.0
    TAIL_LOW_MS = 1.0
    PULSE_EDGE_US = 100

    def __init__(
        self,
        device_name: str = "Dev2",
        exposure_time_us: float = DEFAULT_EXPOSURE_US,
        frames_per_image: int = DEFAULT_FRAMES_PER_IMAGE,
        num_images: int = 1,
        sample_rate: float = DEFAULT_SAMPLE_RATE,
        active_lasers: Optional[List[int]] = None,
    ):
        self.device_name = device_name
        self.exposure_time_us = exposure_time_us
        self.frames_per_image = frames_per_image
        self.num_images = num_images
        self.sample_rate = sample_rate if sample_rate and sample_rate > 0 else self.DEFAULT_SAMPLE_RATE
        self.active_lasers = list(active_lasers) if active_lasers else [self.LASER_488]

        # 预计算
        self.exposure_samples = int(self.exposure_time_us / (1e6 / self.sample_rate))
        self._tail_samples = max(1, int((self.TAIL_LOW_MS / 1000.0) * self.sample_rate))

        # 任务/写入器
        self.do_task: Optional[nidaqmx.Task] = None
        self._writer: Optional[DigitalSingleChannelWriter] = None
        self._image_period_samples: Optional[int] = None

        logger.info("SIM 时间驱动控制器已初始化")
        logger.info(f"  设备: {device_name}")
        logger.info(f"  曝光时间: {exposure_time_us} 微秒")
        logger.info(f"  每张图片帧数: {frames_per_image}")
        logger.info(f"  图片张数: {num_images}")
        logger.info(f"  采样率: {sample_rate} Hz")

    # 基础工具
    @staticmethod
    def _pack_waveform_to_port_uint16(waveform: np.ndarray) -> np.ndarray:
        """
        将按“行=DO线、列=采样点”的 0/1 波形矩阵打包成 16bit 端口掩码序列。

        约定：
        - waveform.shape = (num_lines, num_samples)
        - 第 i 行对应端口的 bit i（即 line0→bit0, line1→bit1, ...）
        - 返回的一维 uint16 数组长度为 num_samples，可直接写入 DO 端口。
        """
        if waveform.ndim != 2:
            raise ValueError("waveform must be 2D (lines, samples)")
        lines, _ = waveform.shape
        if lines > 16:
            raise ValueError("supports up to 16 lines")
        wf = waveform.astype(np.uint16, copy=False)
        weights = (np.uint16(1) << np.arange(lines, dtype=np.uint16))[:, None]
        return np.bitwise_or.reduce(weights * wf, axis=0)

    def generate_frame_waveform(self) -> np.ndarray:
        """
        生成“单帧图像”的 10 路数字波形（未打包，0/1 矩阵）。

        帧结构：
        - 曝光时间 exposure_samples 内：
          * CAM_TRIGGER_LINE = 高（外部曝光触发）
          * 所选激光线 = 高
        - SLM 相关：
          * SLM_ENABLE_LINE：整帧始终为高
          * SLM_TRIGGER_LINE：前 edge_samples 采样为高（上升沿/启动）
          * SLM_FINISH_LINE：曝光结束后 edge_samples 采样为高（结束脉冲）
        """
        trigger_high_samples = self.exposure_samples
        edge_samples = max(1, int((self.PULSE_EDGE_US / 1e6) * self.sample_rate))
        total = trigger_high_samples + edge_samples
        w = np.zeros((10, total), dtype=np.uint8)
        # 相机触发/激光
        w[self.CAM_TRIGGER_LINE, :trigger_high_samples] = 1
        wl_to_line = {
            self.LASER_405: self.LASER_405_LINE,
            self.LASER_488: self.LASER_488_LINE,
            self.LASER_561: self.LASER_561_LINE,
            self.LASER_647: self.LASER_647_LINE,
        }
        for wl in self.active_lasers:
            if wl in wl_to_line:
                w[wl_to_line[wl], :trigger_high_samples] = 1
        # SLM 使能/触发/结束
        w[self.SLM_ENABLE_LINE, :] = 1
        w[self.SLM_TRIGGER_LINE, :edge_samples] = 1
        w[self.SLM_FINISH_LINE, trigger_high_samples:trigger_high_samples + edge_samples] = 1
        return w

    # 构造“单张图片 + 图片间隔”的完整周期波形
    # image_interval_ms 表示：两张图片“开始到开始”的目标时间间隔（ms）
    def _build_image_period_waveform(self, image_interval_ms: float) -> tuple[np.ndarray, float, float]:
        """
        生成一个“单周期”波形，用于连续输出 + 重复生成模式。

        周期定义：
        - 从某张图片“开始采集”的时刻，到“下一张图片开始采集”的时刻。
        - 周期内部包含：
          * PRE_ENABLE_MS 预置（仅 SLM Enable 高）
          * frames_per_image 帧图像，每帧之间 12 ms 间隔（仅 SLM Enable 高）
          * TAIL_LOW_MS 全低尾段（所有线为低）
          * 为满足指定的 start_to_start_ms，在图片结束后追加的全低间隔（gap_ms）

        返回：
        - period_wave: 形状为 (10, total_samples) 的 0/1 波形矩阵
        - image_time_ms: 单张图片自身（含 PRE/12ms 间隔/尾段）的周期用时（ms）
        - gap_ms: 为满足 start_to_start_ms 需要在图片后追加的全低间隔时间（ms）
        """
        # 每帧之间的间隔：12 ms，仅 SLM Enable 为高，保证相机读出完成
        interval_samples = max(1, int((12.0 / 1000.0) * self.sample_rate))

        # 图片前 PRE_ENABLE_MS：仅 SLM Enable 为高
        pre_enable_samples = max(
            1, int((self.PRE_ENABLE_MS / 1000.0) * self.sample_rate)
        )
        pre_wave = np.zeros((10, pre_enable_samples), dtype=np.uint8)
        pre_wave[self.SLM_ENABLE_LINE, :] = 1

        # 图片结束 TAIL_LOW_MS：全低（保持安全，仍算在“单张图片周期时间”内）
        tail_wave = np.zeros((10, self._tail_samples), dtype=np.uint8)

        # 构造单张图片内部波形：pre → (frame + 12ms gap) * (N-1) → frame → tail
        frame_wave = self.generate_frame_waveform()
        segments = [pre_wave]
        for idx in range(self.frames_per_image):
            segments.append(frame_wave)
            if idx < self.frames_per_image - 1:
                gap = np.zeros((frame_wave.shape[0], interval_samples), dtype=np.uint8)
                gap[self.SLM_ENABLE_LINE, :] = 1
                segments.append(gap)
        segments.append(tail_wave)

        # 单张图片整体（从本图片“开始”到“结束”）
        image_wave = np.concatenate(segments, axis=1)
        image_time_ms = image_wave.shape[1] * 1000.0 / self.sample_rate

        # 用户设置的是“图片开始到下一张图片开始”的间隔时间（start_to_start）
        start_to_start_ms = max(0.0, float(image_interval_ms))
        # 需要在图片结束后补多少“全低”时间：
        # gap_ms = start_to_start_ms - 单张图片周期时间（不得为负）
        gap_ms = max(0.0, start_to_start_ms - image_time_ms)
        gap_samples = int(gap_ms * self.sample_rate / 1000.0)

        if start_to_start_ms > 0.0 and start_to_start_ms < image_time_ms:
            logger.warning(
                "请求的图片起始间隔 %.3f ms 小于单张图片周期时间 %.3f ms，"
                "将不再追加图片间隔，全低间隔设为 0。",
                start_to_start_ms,
                image_time_ms,
            )

        if gap_samples > 0:
            gap_wave = np.zeros((10, gap_samples), dtype=np.uint8)
            # 图片间隔阶段全部保持低电平（包括 SLM Enable）
            period_wave = np.concatenate([image_wave, gap_wave], axis=1)
        else:
            period_wave = image_wave

        return period_wave, image_time_ms, gap_ms

    # 连续输出 + 重复生成：以“单张图片 + 图片间隔”为周期，连续输出 num_images 个周期
    def run_acquisition_continuous(self, loop_start_spacing_ms: float = 2000.0) -> bool:
        """
        连续输出采集：

        - 根据当前配置（曝光、帧数等）生成“单张图片”的内部波形，
          再按 loop_start_spacing_ms 计算图片间隔，构造“图片+间隔”的单周期波形。
        - 使用 DO 连续输出 (CONTINUOUS) + 重复生成 (ALLOW_REGENERATION)：
          * 只在任务开始前写入一次单周期波形；
          * 硬件不断循环播放该周期。
        - 通过软件计时：
          * 根据 num_images 和图片起始间隔，预估每张图片的“开始/结束”时间点；
          * 运行中输出每张图片的开始/结束日志（基于实际 elapsed）；
          * 当检测到“最后一张图片的开始”，再等待 image_time_ms 余量后停止任务；
          * safety_limit_s 作为兜底，防止异常情况下任务无法退出。

        参数：
        - loop_start_spacing_ms: 用户希望的“图片开始到图片开始”的时间间隔（ms）

        返回：
        - True: 运行流程完成（包括 cleanup）
        - False: 运行过程中发生异常
        """
        try:
            # 构造单周期波形
            period_wave, image_time_ms, gap_ms = self._build_image_period_waveform(loop_start_spacing_ms)
            self._image_period_samples = period_wave.shape[1]
            period_time_s = self._image_period_samples / self.sample_rate
            start_to_start_ms = image_time_ms + gap_ms

            logger.info(
                "连续输出模式：单周期 = 1 张图片 (%d 帧, 用时≈%.3f ms) + %.3f ms 全低间隔 → 图片拍摄间隔≈%.3f ms，",
                self.frames_per_image,
                image_time_ms,
                gap_ms,
                start_to_start_ms,
            )

            # 配置连续输出 DO 任务（允许重复生成）
            self.do_task = nidaqmx.Task("DO_TimeDriven_Continuous")
            self.do_task.do_channels.add_do_chan(
                lines=f"{self.device_name}/port0/line0:9",
                line_grouping=LineGrouping.CHAN_FOR_ALL_LINES,
            )
            self.do_task.timing.cfg_samp_clk_timing(
                rate=self.sample_rate,
                sample_mode=AcquisitionType.CONTINUOUS,
                samps_per_chan=self._image_period_samples,
            )
            try:
                self.do_task.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
            except Exception:
                pass

            self._writer = DigitalSingleChannelWriter(self.do_task.out_stream)

            buf = self._pack_waveform_to_port_uint16(period_wave)
            self._writer.write_many_sample_port_uint16(buf)

            num_imgs = max(1, int(self.num_images))

            # 预先计算每张图片“开始/结束”的目标时间点（相对于任务 start）
            image_start_times_s = [
                i * (start_to_start_ms / 1000.0) for i in range(num_imgs)
            ]
            image_end_times_s = [
                s + (image_time_ms / 1000.0) for s in image_start_times_s
            ]
            next_start_idx = 0
            next_end_idx = 0

            # 当检测到“最后一张图片开始”时，记录其实际 elapsed，
            # 并在此基础上再加 image_time_ms 作为停止时刻。
            last_start_elapsed_s = None
            stop_at_elapsed_s = None

            # 作为安全上限，仍保留一次“理论总时长”的上浮 20%
            total_time_ms = (num_imgs - 1) * start_to_start_ms + image_time_ms
            total_time_s = total_time_ms / 1000.0
            safety_limit_s = total_time_s * 1.2

            t_start = time.perf_counter()
            self.do_task.start()

            # 对于连续任务，wait_until_done 不会自然返回，这里用 sleep 控制运行时长
            while True:
                now = time.perf_counter()
                elapsed = now - t_start

                # 记录“图片开始采集时间”（实际 elapsed）
                while next_start_idx < num_imgs and elapsed >= image_start_times_s[next_start_idx]:
                    logger.info(
                        "=== 开始采集第 %d/%d 张图片（相对任务开始 %.3f ms）===",
                        next_start_idx + 1,
                        num_imgs,
                        elapsed * 1000.0,
                    )
                    # 若这是最后一张图片，记录其“实际开始时间”
                    if next_start_idx == num_imgs - 1:
                        last_start_elapsed_s = elapsed
                        stop_at_elapsed_s = last_start_elapsed_s + (image_time_ms / 1000.0) + 0.012 # 额外 12ms 保险，保证最后一帧图像读出
                        logger.info(
                            "根据最后一张图片开始时间计算得到的停止时间 = %.3f ms（相对任务开始）",
                            stop_at_elapsed_s * 1000.0,
                        )
                    next_start_idx += 1

                # 记录“图片采集结束时间”（实际 elapsed）
                while next_end_idx < num_imgs and elapsed >= image_end_times_s[next_end_idx]:
                    logger.info(
                        "--- 结束采集第 %d/%d 张图片（相对任务开始 %.3f ms）---",
                        next_end_idx + 1,
                        num_imgs,
                        elapsed * 1000.0,
                    )
                    next_end_idx += 1

                # 首选：依据“最后一张图片开始的实际时间 + image_time_ms”来决定停止
                if stop_at_elapsed_s is not None and elapsed >= stop_at_elapsed_s:
                    break

                # 保险：若由于某种原因未检测到最后一张图片开始，仍在安全上限处强制退出
                if elapsed >= safety_limit_s:
                    logger.warning(
                        "连续输出已达到安全上限时间 %.3f s，强制停止（可能未检测到最后一张图片的开始）。",
                        safety_limit_s,
                    )
                    break

                # 控制休眠间隔，避免忙等
                remaining = (
                    min(stop_at_elapsed_s - elapsed, safety_limit_s - elapsed)
                    if stop_at_elapsed_s is not None
                    else safety_limit_s - elapsed
                )
                time.sleep(max(0.0, min(0.05, remaining)))

            self.do_task.stop()
            t_end = time.perf_counter()
            logger.info(
                "连续输出结束，实际运行时间 ≈ %.3f s，目标图片数 = %d，实际完成图片数 = %d",
                (t_end - t_start),
                num_imgs,
                next_end_idx,
            )
            return True
        except Exception as e:
            logger.error(f"连续模式采集失败: {e}")
            return False
        finally:
            self.cleanup()

    # 资源清理与上下文管理
    def cleanup(self) -> None:
        try:
            if self.do_task:
                self.do_task.stop(); self.do_task.close()
        except Exception:
            pass
        self.do_task = None
        self._writer = None
        logger.info("清理完成")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.cleanup()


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


if __name__ == "__main__":
    raise SystemExit(main())
