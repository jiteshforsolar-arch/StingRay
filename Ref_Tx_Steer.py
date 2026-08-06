import adi
import time
import csv
import sys

# ==========================================
# 1. HARDWARE REGISTER MAPS
# ==========================================
# Tx Gain / Attenuator Registers
TX_GAIN_REGS    = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

# Tx Phase I and Q Vector Modulator Registers
TX_PHASE_I_REGS = {1: 0x020, 2: 0x022, 3: 0x024, 4: 0x026}
TX_PHASE_Q_REGS = {1: 0x021, 2: 0x023, 3: 0x025, 4: 0x027}

# ==========================================
# 2. CORE READ/WRITE FUNCTIONS
# ==========================================
def set_tx_power_direct(adar_device, channel_num, gain_val, bypass_attn):
    """Bypasses driver limits to directly write the 8-bit gain/attenuator register."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80  # Set 8th bit for 15dB bypass (Max Power)
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def get_tx_power_direct(adar_device, channel_num):
    """Reads raw register to extract the true gain value."""
    raw_val = adar_device._ctrl.reg_read(TX_GAIN_REGS[channel_num])
    gain_val = raw_val & 0x7F
    return gain_val

def get_tx_phase_iq(adar_device, channel_num):
    """Reads the raw I and Q vector registers for the given channel."""
    val_i = adar_device._ctrl.reg_read(TX_PHASE_I_REGS[channel_num])
    val_q = adar_device._ctrl.reg_read(TX_PHASE_Q_REGS[channel_num])
    return val_i, val_q

# ==========================================
# 3. MAIN EXECUTION ROUTINE
# ==========================================
if __name__ == "__main__":
    
    # Define the 8 chips on the Stingray board
    chip_names = [
        "csb1_chip1", "csb1_chip2", "csb1_chip3", "csb1_chip4",
        "csb2_chip1", "csb2_chip2", "csb2_chip3", "csb2_chip4"
    ]
    
    devices = []
    print("Connecting to 8 ADAR1000 chips and Activating...")
    for cid in chip_names:
        try:
            # RECTIFIED: Added mandatory array maps to instantiation
            dev = adi.adar1000(
                uri="local:", 
                chip_id=cid,
                array_element_map=[[1, 2, 3, 4]],
                channel_element_map=[2, 1, 4, 3]
            )
            dev.mode = "tx"
            
            # Firstly all chips should be activated
            for ch in dev.channels:
                ch.tx_enable = True
                ch.pa_bias_on = -1.1
            dev.latch_tx_settings()
            
            devices.append((cid, dev))
            print(f" - {cid} Connected and Activated")
        except Exception as e:
            print(f"Warning: Could not connect to {cid}: {e}")

    if not devices:
        sys.exit("No chips connected. Exiting.")

    # Prepare CSV Output with exact requested formatting
    filename = "stingray_32_element_register_dump.csv"
    with open(filename, mode='w', newline='') as file:
        writer = csv.writer(file)
        
        # Write exact requested header
        writer.writerow([
            "Chip Id", "Tx Steer Angle", "Gain", "Element", 
            "Register Address", "Gain Readback", 
            "Register Address", "Phase I", 
            "Register Address", "Phase Q"
        ])
        
        CONSTANT_GAIN = 80
        ATTN_BYPASS = True
        
        print(f"\nStarting Nested Sweep. Logging data to {filename}...")
        
        # LOOP 1: Iterate over each of the 8 Chips
        for chip_idx, (chip_id_str, dev) in enumerate(devices, start=1):
            
            # LOOP 2: Steer Angle from 0 to 360 in steps of 10
            for steer_angle in range(0, 361, 10):
                
                # Apply angle and forced gain to all 4 channels simultaneously
                for ch_idx, ch in enumerate(dev.channels):
                    ch_num = ch_idx + 1
                    
                    # Command Constant Gain Logic
                    set_tx_power_direct(dev, ch_num, CONSTANT_GAIN, bypass_attn=ATTN_BYPASS)
                    
                    # Demand the Phase angle
                    ch.tx_phase = float(steer_angle)
                
                # Latch all changes into the active core of this chip
                dev.latch_tx_settings()
                
                # Tiny wait for physical SPI latching to settle before readback
                time.sleep(0.01)
                
                # LOOP 3: Sequential readback traversing through elements [1, 4]
                for element in range(1, 5):
                    # Readback Registers
                    rb_gain = get_tx_power_direct(dev, element)
                    rb_phase_i, rb_phase_q = get_tx_phase_iq(dev, element)
                    
                    # Look up exact hexadecimal addresses for logging
                    addr_gain = hex(TX_GAIN_REGS[element])
                    addr_phase_i = hex(TX_PHASE_I_REGS[element])
                    addr_phase_q = hex(TX_PHASE_Q_REGS[element])
                    
                    # Write immediately to Excel row (no zero spaces, pure integers/strings)
                    writer.writerow([
                        chip_id_str,         # Chip Id (e.g. csb1_chip1)
                        steer_angle,         # Tx Steer Angle
                        CONSTANT_GAIN,       # Commanded Gain
                        element,             # Element (1 to 4)
                        addr_gain,           # Register Address for Gain
                        rb_gain,             # Gain Readback
                        addr_phase_i,        # Register Address for Phase I
                        rb_phase_i,          # Phase I
                        addr_phase_q,        # Register Address for Phase Q
                        rb_phase_q           # Phase Q
                    ])

    print("\nSweep Complete! All 32 elements processed.")
    print(f"Data saved cleanly to: {filename}")
