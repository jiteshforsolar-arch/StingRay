import adi
import time

class ADTR1107:
    """
    Represents the 6 GHz to 18 GHz Front-End Transmit/Receive module[cite: 9, 11].
    Stores the required bias states for PA (Transmit) and LNA (Receive).
    """
    def __init__(self, element_id):
        self.element_id = element_id
        # Nominal bias voltages required for the ADTR1107
        self.pa_bias_on_volts = -1.1
        self.lna_bias_on_volts = -0.8
        
class ADAR1000Core:
    """
    Wraps the pyadi-iio driver for the 8-16 GHz 4-Channel Beamformer[cite: 9, 11].
    Provides direct register overrides for Vector Modulators, VGA, and ADC reads.
    """
    TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

    def __init__(self, uri, chip_id, array_map, channel_map):
        self.device = adi.adar1000(
            uri=uri, 
            chip_id=chip_id,
            array_element_map=array_map, 
            channel_element_map=channel_map
        )

    def set_mode(self, mode):
        self.device.mode = mode.lower()

    def set_tx_power_direct(self, channel_num, gain_val, bypass_attn):
        """Bypasses driver limits to directly write the 8-bit gain/attenuator register[cite: 17]."""
        reg_addr = self.TX_GAIN_REGS[channel_num]
        raw_val = int(gain_val) & 0x7F
        if bypass_attn:
            raw_val |= 0x80  # Set Bit 7 for 15dB bypass (Max Power)[cite: 17]
        self.device._ctrl.reg_write(reg_addr, raw_val)

    def set_tx_phase(self, channel_idx, phase):
        self.device.channels[channel_idx].tx_phase = phase

    def latch_tx_settings(self):
        self.device.latch_tx_settings()

    def read_temperature(self):
        """Commands the internal ADC to read Channel 4 (Temperature)[cite: 4, 12]."""
        try:
            adc_cmd = 0x80 | (4 & 0x07)
            self.device._ctrl.reg_write(0x032, adc_cmd)
            time.sleep(0.005) # Wait 5ms for conversion
            raw_adc = self.device._ctrl.reg_read(0x033)
            # Formula: Temp = 25.0 + ((Raw - 145) / 0.8)[cite: 4]
            calc_temp = 25.0 + ((raw_adc - 145) / 0.8)
            return f"{calc_temp:.1f}"
        except Exception:
            return "ERR"

    def read_detector_power(self, ch_num):
        """Commands the internal ADC to read detector power[cite: 4, 12]."""
        try:
            adc_channel = ch_num - 1 
            adc_cmd = 0x80 | (adc_channel & 0x07)
            self.device._ctrl.reg_write(0x032, adc_cmd)
            time.sleep(0.005) # Wait 5ms for conversion
            raw_adc = self.device._ctrl.reg_read(0x033)
            return f"{raw_adc}"
        except Exception:
            return "ERR"


class StingrayCell:
    """
    Represents one of the 8 RF cells on the Stingray board.
    Each cell contains 1 ADAR1000 surrounded by 4 ADTR1107s[cite: 9, 11].
    """
    def __init__(self, uri, cell_id):
        self.cell_id = cell_id
        chip_name = f"adar1000_csb_{cell_id}"
        
        # Instantiate the 1 Core ADAR1000[cite: 1, 3]
        self.core = ADAR1000Core(
            uri=uri, 
            chip_id=chip_name,
            array_map=[[1, 2, 3, 4]], 
            channel_map=[2, 1, 4, 3]
        )
        
        # Instantiate the 4 attached ADTR1107 modules[cite: 9, 11]
        self.adtr_modules = [ADTR1107(i) for i in range(1, 5)]

    def setup_single_tx_element(self, element_idx):
        """Disables all channels, then enables and biases only the target element."""
        # 1. Disable all paths first
        for i, c in enumerate(self.core.device.channels):
            c.tx_enable = False
            c.pa_bias_on = 0.0
            c.tx_phase = 0
            self.core.set_tx_power_direct(i + 1, 0x00, False)
            
        # 2. Enable target path and apply correct ADTR1107 PA bias
        target_channel = self.core.device.channels[element_idx]
        target_module = self.adtr_modules[element_idx]
        
        target_channel.tx_enable = True
        target_channel.pa_bias_on = target_module.pa_bias_on_volts
        
        return target_channel
