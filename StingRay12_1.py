import adi
import sys
import time

# ==========================================
# 1. CORE FUNCTIONS
# ==========================================

# Hardware Register Map for TX Gains
TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

def set_tx_power_direct(adar_device, channel_num, gain_val, bypass_attn):
    """Bypasses driver limits to directly write the 8-bit gain/attenuator register."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80  # Set 8th bit for 15dB bypass (Max Power)
    adar_device.reg_write(reg_addr, raw_val)

def get_tx_power_direct(adar_device, channel_num):
    """Reads raw register to verify 8th bit is actually set."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = adar_device.reg_read(reg_addr)
    gain_val = raw_val & 0x7F
    bypass_attn = bool(raw_val & 0x80)
    return gain_val, bypass_attn

def enable_channels(adar_device, configs):
    """Applies the initial dictionary configuration to the physical channels."""
    print("\n--- APPLYING HARDWARE CONFIGURATION ---")
    for i, channel in enumerate(adar_device.channels):
        config = configs[i]
        channel.tx_enable = config["enable"]
        
        if config["enable"]:
            channel.pa_bias_on = -1.1
            channel.tx_phase = config["phase"]
            
            # Direct SPI write, bypassing python properties
            set_tx_power_direct(adar_device, config["channel_num"], config["gain"], config["attn_bypass"])
            
            bypass_status = "BYPASSED (Max Power)" if config["attn_bypass"] else "INSERTED (-15dB)"
            print(f" - CH{config['channel_num']}: ENABLED | Ph: {float(config['phase']):>5.1f}° | Gain: {hex(int(config['gain']))} | 15dB Attn: {bypass_status}")
        else:
            channel.pa_bias_on = 0.0
            channel.tx_phase = 0
            set_tx_power_direct(adar_device, config["channel_num"], 0x00, False)
            print(f" - CH{config['channel_num']}: DISABLED")

    try:
        adar_device.latch_tx_settings()
        print("SUCCESS: Settings latched to active core.")
    except Exception as e:
        print(f"ERROR during latching: {e}")

def readback_registers(adar_device):
    """Reads the current phase and gain directly from the IIO driver/hardware."""
    print("\n--- VERIFYING HARDWARE REGISTERS ---")
    print(f"Readback Global Chip Mode: {adar_device.mode.upper()}")
    for i, channel in enumerate(adar_device.channels):
        read_enable = channel.tx_enable
        if read_enable:
            # Direct SPI read for gain & attenuator state
            rb_gain, rb_attn = get_tx_power_direct(adar_device, i + 1)
            bypass_status = "BYPASSED" if rb_attn else "INSERTED"
            print(f" READ CH{i+1}: Enabled={read_enable} | Phase={float(channel.tx_phase):>5.1f}° | Gain={hex(rb_gain)} | Attn={bypass_status}")
        else:
            print(f" READ CH{i+1}: Enabled={read_enable} (Disabled)")

def sweep_phase_relative(adar_device, configs, ref_idx=0, target_idx=1, hold_time=2.0, step_size=10):
    """
    Sweeps phase 0-360 for a Target channel relative to a FIXED Reference channel.
    Only these two elements are active. Gain is held completely constant.
    """
    print(f"\n--- RELATIVE PHASE SWEEP ---")
    print(f"Fixed Reference: CH{ref_idx+1} | Sweeping Target: CH{target_idx+1}")
    print(f"Phase Step: {step_size}° | Hold Time: {hold_time}s\n")
    
    # Ensure both channels are configured to be enabled
    if not configs[ref_idx]["enable"] or not configs[target_idx]["enable"]:
        print("Error: Both the Reference and Target channels must be enabled in the configs dict.")
        return

    # Step A: Drop ALL channels to disabled to isolate the active pair
    for i, c in enumerate(adar_device.channels):
        c.tx_enable = False
        c.pa_bias_on = 0.0
        c.tx_phase = 0
        set_tx_power_direct(adar_device, i + 1, 0x00, False)
    
    ref_channel = adar_device.channels[ref_idx]
    target_channel = adar_device.channels[target_idx]
    
    # Step B: Lock the Reference Channel to its dictionary values
    ref_channel.tx_enable = True
    ref_channel.pa_bias_on = -1.1
    ref_channel.tx_phase = configs[ref_idx]["phase"]
    set_tx_power_direct(adar_device, ref_idx + 1, configs[ref_idx]["gain"], configs[ref_idx]["attn_bypass"])
    
    # Step C: Turn on the Target Channel (Constant Gain, Phase will sweep)
    target_channel.tx_enable = True
    target_channel.pa_bias_on = -1.1
    set_tx_power_direct(adar_device, target_idx + 1, configs[target_idx]["gain"], configs[target_idx]["attn_bypass"])
    
    # Step D: SWEEP LOOP (Phase only)
    for phase_val in range(0, 361, step_size):
        
        # Apply sweeping phase to Target only
        target_channel.tx_phase = phase_val
        adar_device.latch_tx_settings()
        
        # READBACK FROM HARDWARE
        rb_ref_ph = ref_channel.tx_phase
        rb_tgt_ph = target_channel.tx_phase
        
        # Direct SPI Readbacks to verify the Step Attenuator didn't silently reset
        rb_ref_gn, rb_ref_attn = get_tx_power_direct(adar_device, ref_idx + 1)
        rb_tgt_gn, rb_tgt_attn = get_tx_power_direct(adar_device, target_idx + 1)
        
        # Safely cast all variables to prevent ValueError formatting crashes
        print(f"[Ref CH{ref_idx+1}: Gain {hex(rb_ref_gn)} (Attn {'BYP' if rb_ref_attn else 'INS'}) | Ph {float(rb_ref_ph):>5.1f}°]  --->  "
              f"[Tgt CH{target_idx+1}: Gain {hex(rb_tgt_gn)} (Attn {'BYP' if rb_tgt_attn else 'INS'}) | Input Ph {int(phase_val):>3}° -> SPI Read: {float(rb_tgt_ph):>5.1f}°]")
        
        # HOLD for instrument measurement
        time.sleep(hold_time)

    # Step E: Cleanup and Disable
    ref_channel.tx_enable = False
    ref_channel.pa_bias_on = 0.0
    set_tx_power_direct(adar_device, ref_idx + 1, 0x00, False)
    
    target_channel.tx_enable = False
    target_channel.pa_bias_on = 0.0
    set_tx_power_direct(adar_device, target_idx + 1, 0x00, False)
    
    adar_device.latch_tx_settings()
    print("\nRelative phase sweep complete. Both channels disabled.")

# ==========================================
# 2. MAIN EXECUTION ROUTINE
# ==========================================

if __name__ == "__main__":
    try:
        print("Connecting to local ZCU102 IIO context...")
        device = adi.adar1000(
            uri="local:",
            chip_id="csb1_chip1",
            array_element_map=[[1, 2, 3, 4]],
            channel_element_map=[2, 1, 4, 3]
        )
    except Exception as e:
        sys.exit(f"Failed to connect or find ADAR1000: {e}")

    device.mode = "tx"

    # Base configuration dictionary. 
    # Here we test your exact parameters: Gain 0x1E for both, but different Attenuator states!
    channel_configs = [
        {"channel_num": 1, "enable": True,  "gain": 0x1E, "phase": 0, "attn_bypass": True},   # Element 1 (Reference, Max Power)
        {"channel_num": 2, "enable": True,  "gain": 0x1E, "phase": 0, "attn_bypass": False},  # Element 2 (Target, -15dB Drop)
        {"channel_num": 3, "enable": False, "gain": 0x00, "phase": 0, "attn_bypass": False},
        {"channel_num": 4, "enable": False, "gain": 0x00, "phase": 0, "attn_bypass": False}
    ]

    enable_channels(device, channel_configs)
    time.sleep(1)
    
    # Run the Relative Phase Sweep (Constant Gain)
    # ref_idx=0 (CH1), target_idx=1 (CH2). Steps by 10 degrees, holds for 2.0s per step.
    sweep_phase_relative(device, channel_configs, ref_idx=0, target_idx=1, hold_time=2.0, step_size=10)
    
    print("\nReturning to safe initial state...")
    enable_channels(device, channel_configs)
    readback_registers(device)
