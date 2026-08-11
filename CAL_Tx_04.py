import adi
import sys
import time
import pyvisa
import os
from datetime import datetime

# ==========================================
# 0. SETUP PARAMETERS
# ==========================================
VNA_IP_ADDRESS = "192.168.1.100"
BASE_CSV_FILENAME = "stingray_calibration.csv"

# Hardware Register Maps
TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

# ==========================================
# 1. CORE FUNCTIONS
# ==========================================

def get_unique_filename(base_name):
    """Checks if a file exists and appends an incrementing number to the name."""
    if not os.path.exists(base_name):
        return base_name
    
    name, ext = os.path.splitext(base_name)
    counter = 1
    
    while True:
        new_name = f"{name}_{counter}{ext}"
        if not os.path.exists(new_name):
            return new_name
        counter += 1

def set_tx_power_direct(adar_device, channel_num, gain_val, bypass_attn):
    """Bypasses driver limits to directly write the 8-bit gain/attenuator register."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def get_tx_power_direct(adar_device, channel_num):
    """Reads raw register to verify 8th bit is actually set."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = adar_device._ctrl.reg_read(reg_addr)
    gain_val = raw_val & 0x7F
    bypass_attn = bool(raw_val & 0x80)
    return gain_val, bypass_attn

def get_vna_markers_multi_trace(vna_instrument):
    """
    Queries Markers 1, 2, and 3 on Trace 2 and Trace 5.
    Returns: [Tr2_Mk1, Tr2_Mk2, Tr2_Mk3, Tr5_Mk1, Tr5_Mk2, Tr5_Mk3]
    """
    traces = [2, 5]
    markers = [1, 2, 3]
    data_points = []
    
    try:
        for t in traces:
            vna_instrument.write(f"CALC1:PAR:MNUM {t}")
            for m in markers:
                vna_instrument.write(f"CALC1:MARK{m}:STAT ON")
                vna_instrument.write(f"CALC1:MARK{m}:Y?")
                val = vna_instrument.read().strip()
                # Replace internal commas with spaces so it doesn't break CSV formatting
                clean_val = val.replace(',', ' ') 
                data_points.append(clean_val)
                
        return data_points
    except Exception as e:
        print(f"VNA Error: {e}")
        return ["ERR", "ERR", "ERR", "ERR", "ERR", "ERR"]

def sweep_and_log(adar_device, vna_instrument, vna_idn_string, target_idx, configs, 
                  gain_start=0, gain_end=127, gain_step=20.0, 
                  phase_start=0, phase_end=180, phase_step=2.8, 
                  hold_time=0.5):
    
    ch_num = target_idx + 1
    print(f"\n--- 2D CALIBRATION SWEEP: CH{ch_num} WITH VNA LOGGING ---")
    print(f"Gain Sweep : {gain_start} to {gain_end} (Step: {gain_step})")
    print(f"Phase Sweep: {phase_start}° to {phase_end}° (Step: {phase_step}°)")
    print(f"Hold Time  : {hold_time}s\n")
    
    # 1. Isolate the target channel
    for i, c in enumerate(adar_device.channels):
        c.tx_enable = False
        c.pa_bias_on = 0.0
        c.tx_phase = 0
        set_tx_power_direct(adar_device, i + 1, 0x00, False)
        
    target_channel = adar_device.channels[target_idx]
    target_channel.tx_enable = True
    target_channel.pa_bias_on = -1.1
    target_attn_bypass = configs[target_idx]["attn_bypass"]
    
    actual_filename = get_unique_filename(BASE_CSV_FILENAME)
    
    # Capture Start Time and Initial Temp
    start_time_obj = datetime.now()
    try:
        initial_temp = f"{float(adar_device.temperature) / 1000.0:.1f}"
    except:
        initial_temp = "ERR"
    
    # 2. Open CSV and Write Headers
    with open(actual_filename, mode='w') as f:
        # Top-level meta information
        f.write(f"Start Date:,{start_time_obj.strftime('%Y-%m-%d')}\n")
        f.write(f"Start Time:,{start_time_obj.strftime('%H:%M:%S')}\n")
        f.write(f"Temperature :,{initial_temp} degree in C\n")
        
        # Write VNA IDN
        f.write(f"Equipment Info:,{vna_idn_string}\n")
        f.write("Marker Mapping:,Assign Tr5 for Gain; Tr 2 for Phase; Marker 1 -->10GHz; Marker 2 --> 9.975GHz; Marker 3--> 10.025GHz\n\n")
        
        # Column Headers
        f.write("Freq,Demanded Gain,Demanded Phase,Readback Gain,Readback Phase,Attenuator Status,Gain(Measured),Phase(Measured),Temperature(C)\n")
        
        # 3. Execution Loop
        gain_val = float(gain_start)
        
        while gain_val <= gain_end:
            # Hardware safety limit
            if gain_val > 127: 
                gain_val = 127
            
            phase_val = float(phase_start)
            
            while phase_val <= phase_end:
                
                # Apply Hardware Settings
                set_tx_power_direct(adar_device, ch_num, int(gain_val), target_attn_bypass)
                target_channel.tx_phase = phase_val
                adar_device.latch_tx_settings()
                time.sleep(hold_time)
                
                # Hardware Readbacks
                rb_tgt_gn, rb_tgt_attn = get_tx_power_direct(adar_device, ch_num)
                rb_tgt_ph = float(target_channel.tx_phase)
                attn_str = "INS" if not rb_tgt_attn else "BYP"
                
                # Fetch ADAR1000 Internal Temperature
                try:
                    chip_temp = f"{float(adar_device.temperature) / 1000.0:.1f}"
                except:
                    chip_temp = "ERR"
                
                # VNA Query
                # Returns: [Tr2_Mk1, Tr2_Mk2, Tr2_Mk3, Tr5_Mk1, Tr5_Mk2, Tr5_Mk3]
                vna_vals = get_vna_markers_multi_trace(vna_instrument)
                
                # Base parameters shared across all 3 rows
                base_params = [int(gain_val), f"{phase_val:.1f}", rb_tgt_gn, f"{rb_tgt_ph:.1f}", attn_str]
                
                # Row 1: 9.975 GHz (Marker 2)
                row1 = ["9.975GHz"] + base_params + [vna_vals[4], vna_vals[1], chip_temp]
                # Row 2: 10 GHz (Marker 1)
                row2 = ["10GHz"] + base_params + [vna_vals[3], vna_vals[0], chip_temp]
                # Row 3: 10.025 GHz (Marker 3)
                row3 = ["10.025GHz"] + base_params + [vna_vals[5], vna_vals[2], chip_temp]
                
                # Write the 3 rows to the CSV
                f.write(",".join(map(str, row1)) + "\n")
                f.write(",".join(map(str, row2)) + "\n")
                f.write(",".join(map(str, row3)) + "\n")
                f.flush()
                
                print(f"Logged 3 Freqs -> Gain: {int(gain_val):3} | Phase: {phase_val:>5.1f}° | Temp: {chip_temp}°C")
                
                phase_val += phase_step
            gain_val += gain_step

        # Write Footer with End Date/Time
        end_time_obj = datetime.now()
        f.write(f"\nEnd Date:,{end_time_obj.strftime('%Y-%m-%d')}\n")
        f.write(f"End Time:,{end_time_obj.strftime('%H:%M:%S')}\n")

    # Cleanup
    target_channel.tx_enable = False
    target_channel.pa_bias_on = 0.0
    set_tx_power_direct(adar_device, ch_num, 0x00, False)
    adar_device.latch_tx_settings()
    print(f"\nSaved all sweep data to {actual_filename}")

# ==========================================
# 2. MAIN EXECUTION
# ==========================================

if __name__ == "__main__":
    
    print(f"Connecting to VNA at {VNA_IP_ADDRESS}...")
    vna_idn_info = "Unknown Equipment"
    try:
        rm = pyvisa.ResourceManager('@py') 
        vna = rm.open_resource(f"TCPIP0::{VNA_IP_ADDRESS}::5025::SOCKET")
        vna.read_termination = '\n'
        vna.write_termination = '\n'
        vna.timeout = 5000 
        
        # Fetch the SCPI Equipment String (Sno, model, etc.)
        vna_idn_info = vna.query('*IDN?').strip()
        vna_idn_info = vna_idn_info.replace(',', ' | ')
        print(f"VNA Connected: {vna_idn_info}")
    except Exception as e:
        sys.exit(f"Failed to connect to VNA: {e}")

    print("\nConnecting to ADAR1000...")
    try:
        device = adi.adar1000(uri="local:", chip_id="csb1_chip1", 
                              array_element_map=[[1, 2, 3, 4]], 
                              channel_element_map=[2, 1, 4, 3])
        device.mode = "tx"
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000: {e}")

    channel_configs = [
        {"channel_num": 1, "enable": True,  "attn_bypass": True},   # TARGET ELEMENT
        {"channel_num": 2, "enable": False, "attn_bypass": False},  
        {"channel_num": 3, "enable": False, "attn_bypass": False},
        {"channel_num": 4, "enable": False, "attn_bypass": False}
    ]

    sweep_and_log(
        adar_device=device, 
        vna_instrument=vna,
        vna_idn_string=vna_idn_info,
        target_idx=0, 
        configs=channel_configs,
        gain_start=0,          # <--- SET YOUR START GAIN HERE
        gain_end=127,          # <--- SET YOUR END GAIN HERE
        gain_step=20.0,        
        phase_start=0,         # <--- SET YOUR START PHASE HERE
        phase_end=180,         # <--- SET YOUR END PHASE HERE
        phase_step=2.8,        
        hold_time=0.5          
    )
    
    vna.close()
