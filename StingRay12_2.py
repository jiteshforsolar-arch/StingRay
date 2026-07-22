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
    # Use ._ctrl to access the underlying libiio device for raw SPI writes
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def get_tx_power_direct(adar_device, channel_num):
    """Reads raw register to verify 8th bit is actually set."""
    reg_addr = TX_GAIN_REGS[channel_num]
    # Use ._ctrl to access the underlying libiio device for raw SPI reads
    raw_val = adar_device._ctrl.reg_read(reg_addr)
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
            print(f" - CH{config['channel_num']}: ENABLED | Ph: {float(config['phase']):>5.1f}° | Gain: {int(config['gain'])} ({hex(int(config['gain']))}) | 15dB Attn: {bypass_status}")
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
            print(f" READ CH{i+1}: Enabled={read_enable} | Phase={float(channel.tx_phase):>5.1f}° | Gain={rb_gain} ({hex(rb_gain)}) | Attn={bypass_status}")
        else:
            print(f" READ CH{i+1}: Enabled={read_enable} (Disabled)")

def sweep_gain_individually_pulsed(adar_device, configs, hold_time=10.0, disable_time=2.0):
    """
    Sweeps gain from 30 to 80 in steps of 5 individually per channel.
    10 seconds ON, 2 seconds OFF. Attenuator is strictly bypassed.
    """
    print(f"\n--- PULSED INDIVIDUAL GAIN SWEEP ---")
    print(f"Range: 30 to 80 (Step 5) | Attenuator: BYPASSED | Hold: {hold_time}s | Disable: {disable_time}s\n")
    
    for target_idx, target_channel in enumerate(adar_device.channels):
        # Skip this channel completely if it is disabled in the initial config
        if not configs[target_idx]["enable"]:
            continue
            
        print(f">>> Starting Pulsed Sweep on ONLY CH{target_idx+1} <<<")
        constant_phase = configs[target_idx]["phase"]
        
        # Step A: Drop ALL channels to disabled to isolate the target
        for i, c in enumerate(adar_device.channels):
            c.tx_enable = False
            c.pa_bias_on = 0.0
            c.tx_phase = 0
            set_tx_power_direct(adar_device, i + 1, 0x00, False)
        adar_device.latch_tx_settings()
        
        # Step B: Sweep only the target channel (Gain 30 to 80, step 5)
        for gain_val in range(30, 81, 5):
            
            # 1. ENABLE AND SET GAIN (Phase Constant, Attenuator Bypassed = True)
            target_channel.tx_enable = True
            target_channel.pa_bias_on = -1.1
            target_channel.tx_phase = constant_phase
            set_tx_power_direct(adar_device, target_idx + 1, gain_val, bypass_attn=True)
            adar_device.latch_tx_settings()
            
            # 2. READBACK FROM HARDWARE
            rb_gain, rb_attn = get_tx_power_direct(adar_device, target_idx + 1)
            bypass_status = "BYPASSED" if rb_attn else "INSERTED"
            
            print(f"  CH{target_idx+1} | Tgt Gain: {gain_val:2d} | Ph: {float(constant_phase):>5.1f}° | "
                  f"SPI Read -> Gain: {rb_gain:2d} ({hex(rb_gain)}), Attn: {bypass_status} | Status: ON")
            
            # 3. HOLD (Wait for instrument measurement)
            time.sleep(hold_time)
            
            # 4. DISABLE
            target_channel.tx_enable = False
            target_channel.pa_bias_on = 0.0
            set_tx_power_direct(adar_device, target_idx + 1, 0x00, bypass_attn=True)
            adar_device.latch_tx_settings()
            print(f"  CH{target_idx+1} | Status: DISABLED (Waiting {disable_time}s)...")
            
            # 5. OFF TIME (Wait before next pulse)
            time.sleep(disable_time)

    print("\nIndividual pulsed sweep complete.")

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

    # Base configuration. The sweep function will enforce bypass=True internally.
    channel_configs = [
        {"channel_num": 1, "enable": True,  "gain": 30, "phase": 0, "attn_bypass": True},
        {"channel_num": 2, "enable": True,  "gain": 30, "phase": 0, "attn_bypass": True},
        {"channel_num": 3, "enable": False, "gain": 0,  "phase": 0, "attn_bypass": False},
        {"channel_num": 4, "enable": False, "gain": 0,  "phase": 0, "attn_bypass": False}
    ]

    enable_channels(device, channel_configs)
    time.sleep(1)
    
    # Run the Pulsed Gain Sweep (30 to 80, step 5, 10s ON, 2s OFF)
    sweep_gain_individually_pulsed(device, channel_configs, hold_time=10.0, disable_time=2.0)
    
    print("\nReturning to safe initial state...")
    enable_channels(device, channel_configs)
    readback_registers(device)
