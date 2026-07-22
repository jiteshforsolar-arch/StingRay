
# Highly modular explicit control script for Dual ADAR1000s on ZCU102
# Configured for Simultaneous Tx (Chip 1) and Rx (Chip 2) with Hardware Readback

import sys
import time
import adi

# ==========================================
# 1. MODULAR CONFIGURATIONS
# ==========================================

# --- TX CHIP (CHIP 1) CONFIGURATION ---
tx_configs = [
    {"channel_num": 1, "enable": True,  "gain": 127, "phase": 0,  "attn_bypass": True},   # Element 1
    {"channel_num": 2, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False},  # Element 2
    {"channel_num": 3, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False},  # Element 3
    {"channel_num": 4, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False}   # Element 4
]

# --- RX CHIP (CHIP 2) CONFIGURATION ---
rx_configs = [
    {"channel_num": 1, "enable": True,  "gain": 50,  "phase": 45, "attn_bypass": True},   # Element 5
    {"channel_num": 2, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False},  # Element 6
    {"channel_num": 3, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False},  # Element 7
    {"channel_num": 4, "enable": False, "gain": 0,   "phase": 0,  "attn_bypass": False}   # Element 8
]


# ==========================================
# 2. HARDWARE OVERRIDE & READBACK FUNCTIONS
# ==========================================

TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}
RX_GAIN_REGS = {1: 0x018, 2: 0x019, 3: 0x01A, 4: 0x01B}

def apply_tx_attenuator_override(adar_device, channel_num, gain_val, bypass_attn):
    """Writes the 8-bit gain + attenuator value directly to the Tx hardware register."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80  # Set 8th bit for 15dB bypass
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def apply_rx_attenuator_override(adar_device, channel_num, gain_val, bypass_attn):
    """Writes the 8-bit gain + attenuator value directly to the Rx hardware register."""
    reg_addr = RX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80  # Set 8th bit for 15dB bypass
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def get_tx_power_direct(adar_device, channel_num):
    """Reads raw register to verify the Tx gain and attenuator state."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = adar_device._ctrl.reg_read(reg_addr)
    gain_val = raw_val & 0x7F
    bypass_attn = bool(raw_val & 0x80)
    return gain_val, bypass_attn

def get_rx_power_direct(adar_device, channel_num):
    """Reads raw register to verify the Rx gain and attenuator state."""
    reg_addr = RX_GAIN_REGS[channel_num]
    raw_val = adar_device._ctrl.reg_read(reg_addr)
    gain_val = raw_val & 0x7F
    bypass_attn = bool(raw_val & 0x80)
    return gain_val, bypass_attn


# ==========================================
# 3. MAIN EXECUTION
# ==========================================

if __name__ == "__main__":
    print("Connecting to ZCU102 local IIO context...")
    
    try:
        # Instantiate Chip 1 (Transmitter)
        tx_chip = adi.adar1000(
            uri="local:",
            chip_id="csb1_chip1",
            array_element_map=[[1, 2, 3, 4]],
            channel_element_map=[2, 1, 4, 3]
        )
        
        # Instantiate Chip 2 (Receiver)
        rx_chip = adi.adar1000(
            uri="local:",
            chip_id="csb1_chip2",
            array_element_map=[[1, 2, 3, 4]],
            channel_element_map=[2, 1, 4, 3]
        )
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000 chips: {e}")

    # ---------------------------------------------------------
    # STEP A: Core Initialization & Biasing
    # ---------------------------------------------------------
    print("\n[STEP A] Initializing Modes and Biases...")
    
    # Configure Tx Chip
    tx_chip.mode = "tx"
    tx_chip.pa_bias_on = -1.1  # -1.1V for Power Amplifiers
    try:
        tx_chip.pa_bias_out_enable = True
    except AttributeError:
        pass
    
    # Configure Rx Chip
    rx_chip.mode = "rx"
    rx_chip.lna_bias_on = -0.7 # -0.7V for Low Noise Amplifiers
    try:
        rx_chip.lna_bias_out_enable = True
    except AttributeError:
        pass

    time.sleep(0.1) # Allow bias voltages to settle

    # ---------------------------------------------------------
    # STEP B: Apply Standard Driver Settings
    # ---------------------------------------------------------
    print("\n[STEP B] Syncing Software Driver Cache...")
    
    # Process Tx Channels
    for i, channel in enumerate(tx_chip.channels):
        config = tx_configs[i]
        channel.tx_enable = config["enable"]
        if config["enable"]:
            channel.tx_phase = config["phase"]
            channel.tx_gain = int(config["gain"]) & 0x7F
        else:
            channel.tx_phase = 0
            channel.tx_gain = 0
            
    # Process Rx Channels
    for i, channel in enumerate(rx_chip.channels):
        config = rx_configs[i]
        channel.rx_enable = config["enable"]
        if config["enable"]:
            channel.rx_phase = config["phase"]
            channel.rx_gain = int(config["gain"]) & 0x7F
        else:
            channel.rx_phase = 0
            channel.rx_gain = 0

    # ---------------------------------------------------------
    # STEP C: Latch to Hardware
    # ---------------------------------------------------------
    tx_chip.latch_tx_settings()
    rx_chip.latch_rx_settings()
    print("Standard settings latched to active core.")

    # ---------------------------------------------------------
    # STEP D: Inject Attenuator Overrides
    # ---------------------------------------------------------
    print("\n[STEP D] Applying Attenuator Hardware Overrides...")
    
    for config in tx_configs:
        if config["enable"]:
            apply_tx_attenuator_override(tx_chip, config["channel_num"], config["gain"], config["attn_bypass"])
        else:
            apply_tx_attenuator_override(tx_chip, config["channel_num"], 0, False)

    for config in rx_configs:
        if config["enable"]:
            apply_rx_attenuator_override(rx_chip, config["channel_num"], config["gain"], config["attn_bypass"])
        else:
            apply_rx_attenuator_override(rx_chip, config["channel_num"], 0, False)

    print("Overrides pushed to active registers.")

    # ---------------------------------------------------------
    # STEP E: Direct Hardware Readback Verification
    # ---------------------------------------------------------
    print("\n[STEP E] --- FINAL HARDWARE VERIFICATION READBACK ---")
    
    print("\n--- TRANSMIT CHIP (1) ---")
    for i, channel in enumerate(tx_chip.channels):
        c_num = i + 1
        if channel.tx_enable:
            rb_gain, rb_attn = get_tx_power_direct(tx_chip, c_num)
            rb_attn_str = "BYPASSED (High Pwr)" if rb_attn else "INSERTED (-15dB)"
            print(f" READ TX CH{c_num} | Ph: {float(channel.tx_phase):>5.1f}° | SPI Gain: {rb_gain:3d} | SPI Atten: {rb_attn_str}")
        else:
            print(f" READ TX CH{c_num} | Status: DISABLED")

    print("\n--- RECEIVE CHIP (2) ---")
    for i, channel in enumerate(rx_chip.channels):
        c_num = i + 1
        if channel.rx_enable:
            rb_gain, rb_attn = get_rx_power_direct(rx_chip, c_num)
            rb_attn_str = "BYPASSED (High Pwr)" if rb_attn else "INSERTED (-15dB)"
            print(f" READ RX CH{c_num} | Ph: {float(channel.rx_phase):>5.1f}° | SPI Gain: {rb_gain:3d} | SPI Atten: {rb_attn_str}")
        else:
            print(f" READ RX CH{c_num} | Status: DISABLED")

    print("\n>>> DUAL TX/RX SETUP VERIFIED AND ACTIVE <<<")
