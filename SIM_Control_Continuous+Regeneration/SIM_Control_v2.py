import numpy as np
import nidaqmx
from nidaqmx.constants import AcquisitionType, LineGrouping

class SIMSequenceController:
    def __init__(self, device_name="Dev2", sample_rate=100000):
        self.device_name = device_name
        self.sample_rate = sample_rate
        # 端口映射
        self.BITS = {
            'SLM_EN':    1 << 0, # Line 0: SLM 总使能
            'SLM_TRIG':  1 << 1, # Line 1: SLM 触发 (切图)
            'SLM_FIN':   1 << 2, # Line 2: SLM 完成 (握手)
            'CAM_TRIG':  1 << 5, # Line 5: 相机触发
            'L405':      1 << 8, # Line 8: 激光 405 (注意：保持了您的 Line 8 设置)
            'L488':      1 << 7, # Line 7: 激光 488
            'L561':      1 << 6, # Line 6: 激光 561
            'L647':      1 << 9  # Line 9: 激光 647
        }

    def _ms_to_samps(self, ms):
        """毫秒 -> 采样点数"""
        return int(ms * self.sample_rate / 1000)

    def _generate_single_frame(self, exposure_ms, laser_mask):
        """
        生成【单帧】波形 (9帧中的其中1帧)
        时序: SLM Trig -> 曝光 -> SLM Fin
        注意: 在此函数内 SLM_EN 始终为高
        """
        # 参数定义
        trig_width_ms = 1.0  # SLM Trigger 脉宽
        fin_width_ms = 1.0   # SLM Finish 脉宽
        
        # 阶段 1: SLM Trigger (脉冲)
        # 仅 SLM_EN + SLM_TRIG 高
        samps_trig = self._ms_to_samps(trig_width_ms)
        wave_trig = np.full(samps_trig, self.BITS['SLM_EN'] | self.BITS['SLM_TRIG'], dtype=np.uint32)
        
        # 阶段 2: 曝光 (相机 + 激光)
        # 仅 SLM_EN + CAM_TRIG + 激光 高 (SLM_TRIG 拉低)
        samps_exp = self._ms_to_samps(exposure_ms)
        wave_exp = np.full(samps_exp, self.BITS['SLM_EN'] | self.BITS['CAM_TRIG'] | laser_mask, dtype=np.uint32)
        
        # 阶段 3: SLM Finish (脉冲)
        # 仅 SLM_EN + SLM_FIN 高
        samps_fin = self._ms_to_samps(fin_width_ms)
        wave_fin = np.full(samps_fin, self.BITS['SLM_EN'] | self.BITS['SLM_FIN'], dtype=np.uint32)
        
        # 拼接单帧
        return np.concatenate([wave_trig, wave_exp, wave_fin])

    def _generate_sim_stack_wave(self, exposure_ms, interval_ms, wavelengths, 
                                 frames_per_sim=9, frame_gap_ms=12.0):
        """
        生成【一张 SIM 图片】的完整波形 (包含 9 帧 + 预使能 + 尾部间隔)
        """
        # 1. 确定激光掩码
        if not isinstance(wavelengths, (list, tuple)):
            wavelengths = [wavelengths]
        laser_mask = 0
        for wl in wavelengths:
            if wl == 405: laser_mask |= self.BITS['L405']
            elif wl == 488: laser_mask |= self.BITS['L488']
            elif wl == 561: laser_mask |= self.BITS['L561']
            elif wl == 647: laser_mask |= self.BITS['L647']

        # 2. 生成【头部预使能】 (Pre-Enable)
        # 要求: 仅 SLM_EN 高, 持续 1ms
        samps_pre = self._ms_to_samps(1.0)
        wave_pre = np.full(samps_pre, self.BITS['SLM_EN'], dtype=np.uint32)

        # 3. 生成【9 帧序列】
        # 定义帧间空隙 (等待相机读出结束)
        samps_gap = self._ms_to_samps(frame_gap_ms)
        wave_inter_gap = np.full(samps_gap, self.BITS['SLM_EN'], dtype=np.uint32)
        
        # 生成标准单帧
        single_frame_wave = self._generate_single_frame(exposure_ms, laser_mask)
        
        frames_list = []
        for i in range(frames_per_sim):
            frames_list.append(single_frame_wave)
            # 如果不是最后一帧，在帧后加一个空隙
            if i < frames_per_sim - 1:
                frames_list.append(wave_inter_gap)
        
        wave_stack_body = np.concatenate(frames_list)

        # 4. 生成【尾部间隔】 (SIM Image Interval)
        # 要求: 9帧结束后，进入长间隔，此时 SLM_EN 拉低 (全0)
        samps_interval = self._ms_to_samps(interval_ms)
        wave_interval = np.zeros(samps_interval, dtype=np.uint32)

        # 5. 整体拼接: Pre(1ms) -> [Frame1..9] -> Interval
        return np.concatenate([wave_pre, wave_stack_body, wave_interval])

    def run_sequence(self, sim_config_list):
        """
        执行 SIM 采集序列
        :param sim_config_list: 配置列表
           [{'wl': [488, 561], 'exp': 50, 'gap': 100}, ...]
        """
        print(f"正在构建 {len(sim_config_list)} 张 SIM 图片 (每张含9帧) 的波形...")
        
        wave_segments = []
        for cfg in sim_config_list:
            wl = cfg.get('wl', 488)
            exp = cfg.get('exp', 50.0) # 曝光时间 (ms)
            gap = cfg.get('gap', 500.0) # SIM 图片之间的间隔 (ms)
            
            # 生成这一张 SIM 图 (9帧)
            seg = self._generate_sim_stack_wave(exp, gap, wl)
            wave_segments.append(seg)
        
        # 拼接总波形
        full_waveform = np.concatenate(wave_segments)
        total_samples = len(full_waveform)
        duration_sec = total_samples / self.sample_rate
        
        # 显示内存占用 和时间预估
        print(f"波形构建完成: 总点数 {total_samples}, 预计耗时 {duration_sec:.2f} 秒")
        print(f"内存占用: {full_waveform.nbytes / 1024 / 1024:.2f} MB")

        # 硬件执行
        try:
            with nidaqmx.Task("SIM_Sequence_Task") as task:
                task.do_channels.add_do_chan(
                    f"{self.device_name}/port0/line0:9",
                    line_grouping=LineGrouping.CHAN_FOR_ALL_LINES
                )
                task.timing.cfg_samp_clk_timing(
                    rate=self.sample_rate,
                    sample_mode=AcquisitionType.FINITE,
                    samps_per_chan=total_samples
                )
                print("开始采集...")
                task.write(full_waveform, auto_start=True)
                task.wait_until_done(timeout=duration_sec + 5.0)
                print("采集完成！")
                
        except nidaqmx.DaqError as e:
            print(f"硬件错误: {e}")

# ================= 使用示例 =================
if __name__ == "__main__":
    # 请确保 device_name 与 NI MAX 中一致
    controller = SIMSequenceController(device_name="Dev2", sample_rate=100000)
    
    sequence = []
    
    # 示例: 拍摄 10 张 SIM 图片 (每张包含9个相位)
    # 使用 488nm 和 561nm 双色同时激发
    # 曝光 20ms, 两张 SIM 图片之间休息 200ms
    for _ in range(10):
        sequence.append({
            'wl': [488, 561], 
            'exp': 20, 
            'gap': 200 
        })
        
    controller.run_sequence(sequence)