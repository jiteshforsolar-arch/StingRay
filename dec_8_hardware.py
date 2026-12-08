# ============================================================================
# PROPRIETARY AND CONFIDENTIAL
#
# Copyright (c) 2026 Solar Defence and Aerospace Limited /Elecronics Systems. All rights reserved.
#
# Project    : Pratap Radar
# File       : hardware.py
# Author     : Jitesh Nath 
# Revision   : Rev 1.1
# Date       : 08-Dec-2026
#
# This source code and associated technical information are proprietary and
# confidential information of Solar Defence and Aerospace Limited /Elecronics Systems. 
# Unauthorized copying, modification, distribution, disclosure, or use is prohibited.
#
# ============================================================================
# Revision History
#
# Rev 1.0 | 27-Nov-2026 | Jitesh Nath | Initial release
# Rev 1.1 | 08-Dec-2026 | Jitesh Nath | Added Rx gain register map, direct Rx power control, and single Rx element setup
#
# ============================================================================
import adi
import time

class ADTR1107:
    """
    Represents the 6 GHz to 18 GHz Front-End Transmit/Receive module.
    """
    def __init__(self, element_id):
        self.element_id = element_id
        self.pa_bias_on_volts = -1.1   # Typical gate voltage for PA
        self.lna_bias_on_volts = -0.8  # Typical gate voltage for LNA

class ADAR1000:
    """
    Wraps the pyadi-iio driver for the 8-16 GHz Beamformer Core.
    """
    TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}
    RX_GAIN_REGS = {1: 0x010, 2: 0x011, 3: 0x012, 4: 0x013}

    def __init__(self, uri, chip_id):
        self.device = adi.adar1000(
            uri=uri,
            chip_id=chip_id,
            array_element_map=[[1, 2, 3, 4]],
            channel_element_map=[2, 1, 4, 3]
        )

    def set_tx_power_direct(self, channel_num, gain_val, bypass_attn):
        """Bypasses driver limits to directly write the 8-bit gain/attenuator register."""
        reg_addr = self.TX_GAIN_REGS[channel_num]
        raw_val = int(gain_val) & 0x7F
        if bypass_attn:
            raw_val |= 0x80  # Set 8th bit for 15dB bypass (Max Power)
        self.device._ctrl.reg_write(reg_addr, raw_val)

    def set_rx_power_direct(self, channel_num, gain_val, bypass_attn):
        """Bypasses driver limits to directly write the 8-bit Rx gain/attenuator register."""
        reg_addr = self.RX_GAIN_REGS[channel_num]
        raw_val = int(gain_val) & 0x7F
        if bypass_attn:
            raw_val |= 0x80  # Set 8th bit for 15dB bypass (Max Power)
        self.device._ctrl.reg_write(reg_addr, raw_val)

    def get_rx_power_direct(self, channel_num):
        """Reads raw Rx gain register to verify 7-bit gain and 8th-bit attenuator state."""
        reg_addr = self.RX_GAIN_REGS[channel_num]
        raw_val = self.device._ctrl.reg_read(reg_addr)
        gain_val = raw_val & 0x7F
        bypass_attn = bool(raw_val & 0x80)
        return gain_val, bypass_attn

    def read_temperature(self):
        """
        Reads internal ADC Channel 0 (Temperature).
        Requires setting ADC_EN, CLK_EN, and ST_CONV (0x70) + MUX (0b000).
        """
        try:
            # MUX_SEL for Temp is 0b000
            adc_cmd = 0x70 | (0 << 1)
            self.device._ctrl.reg_write(0x032, adc_cmd)
            time.sleep(0.01) # Wait for conversion
            raw_adc = self.device._ctrl.reg_read(0x033)
            # Nominal 145 at 25C, 0.8 LSB/C slope
            calc_temp = 25.0 + ((raw_adc - 145) / 0.8)
            return f"{calc_temp:.1f}"
        except Exception:
            return "ERR"

    def read_detector_power(self, ch_num):
        """
        Reads internal ADC Channels 1-4 (DET1 to DET4).
        Returns the raw 8-bit decimal representation (0-255) of the coupled power.
        """
        try:
            # ch_num 1-4 maps to MUX_SEL 0b001 - 0b100
            adc_cmd = 0x70 | (ch_num << 1) 
            self.device._ctrl.reg_write(0x032, adc_cmd)
            time.sleep(0.01) # Wait for conversion
            raw_adc = self.device._ctrl.reg_read(0x033)
            return raw_adc
        except Exception:
            return "ERR"

class StingrayCell:
    """
    Represents one of the 8 RF cells on the Stingray board.
    Composed of 1 ADAR1000 and 4 ADTR1107 modules.
    """
    def __init__(self, uri, cell_id):
        self.cell_id = cell_id
        chip_name = f"adar1000_csb_{cell_id}"
        
        self.core = ADAR1000(uri=uri, chip_id=chip_name)
        self.adtr_modules = [ADTR1107(i) for i in range(1, 5)]

    def setup_single_tx_element(self, element_idx):
        """Disables all paths, then enables/biases only the target element."""
        # 1. Safely disable all 4 channels
        for i, channel in enumerate(self.core.device.channels):
            channel.tx_enable = False
            channel.pa_bias_on = 0.0
            channel.tx_phase = 0
            self.core.set_tx_power_direct(i + 1, 0x00, False)
            
        # 2. Enable target channel and apply correct ADTR1107 PA bias
        target_channel = self.core.device.channels[element_idx]
        target_module = self.adtr_modules[element_idx]
        
        target_channel.tx_enable = True
        target_channel.pa_bias_on = target_module.pa_bias_on_volts
        
        return target_channel

    def setup_single_rx_element(self, element_idx, lna_bias=-0.7):
        """Disables all Rx paths, biases the external ADTR1107 LNAs, and enables only the target element."""
        # 1. Wake up the external ADTR1107 LNAs (matches working Rx bias of -0.7V)
        self.core.device.lna_bias_on = lna_bias
        try:
            self.core.device.lna_bias_out_enable = True
        except AttributeError:
            pass

        # 2. Safely disable all 4 Rx channels
        for i, channel in enumerate(self.core.device.channels):
            channel.rx_enable = False
            channel.rx_phase = 0
            self.core.set_rx_power_direct(i + 1, 0x00, False)

        # 3. Enable target Rx channel
        target_channel = self.core.device.channels[element_idx]
        target_channel.rx_enable = True

        # 4. Latch initial Rx configuration into the active core
        self.core.device.latch_rx_settings()

        return target_channel
