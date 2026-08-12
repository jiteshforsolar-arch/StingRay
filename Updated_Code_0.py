import adi
import os
import csv
import sys
import time
import pyvisa
from datetime import datetime
from tqdm import tqdm

# ==========================================
# 0. SETUP & PARAMETERS
# ==========================================
VNA_IP_ADDRESS = "192.168.1.100"  # Equipment IP address
BASE_NAME = "Beamformer_calibration"
TEST_MODE = "TX"                  # "TX" or "RX"
LAB_TEMP = 25
ENGINEER = "Mayank Sisodiya"

# VNA Trace Mapping (Configure these to match your PNA display)
TR_GAIN  = 2
TR_PHASE = 5
TR_PIN   = 3  # Trace for Input Power (e.g., R1 receiver)
TR_POUT  = 4  # Trace for Output Power (e.g., B receiver)

# Hardware Register Maps
TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

# ==========================================
# 1. SCPI INSTRUMENT FUNCTIONS
# ==========================================
def check_scpi_error(vna):
    while True:
        resp = vna.query("SYST:ERR?").strip()
        code, msg = resp.split(",", 1)
        code = int(code)
        if code == 0:
            break
        print(f"[SCPI ERROR] {code} : {msg}")
    return code, msg

def scpi_write(vna, cmd):
    """Send SCPI Command and check for error"""
    # print(f"TX>>>{cmd}") # Uncomment for deep debugging
    vna.write(cmd)
    check_scpi_error(vna)

def scpi_query(vna, cmd):
    """Execute SCPI query and check for error"""
    # print(f"TX>>>{cmd}") # Uncomment for deep debugging
    response = vna.query(cmd)
    # print(f"RX<<<{response}")
    check_scpi_error(vna)
    return response.strip()

def set_marker_freq(vna, trace_no, marker_no, freq_hz):
    """Set marker frequency on specified trace."""
    scpi_write(vna, f"CALC1:PAR:MNUM {trace_no}")
    scpi_write(vna, f"CALC1:MARK{marker_no}:STAT ON")
    scpi_write(vna, f"CALC1:MARK{marker_no}:X {freq_hz}")

def read_marker(vna, trace_no, marker_no):
    """Read marker frequency and measurement value."""
    scpi_write(vna, f"CALC1:PAR:MNUM {trace_no}")
    freq = float(scpi_query(vna, f"CALC1:MARK{marker_no}:X?"))
    y_data = scpi_query(vna, f"CALC1:MARK{marker_no}:Y?")
    # VNA might return "mag,phase". Take the primary value.
    values = [float(x) for x in y_data.split(",")]
    return freq, values[0] 

# ==========================================
# 2. ADAR1000 HARDWARE FUNCTIONS
# ==========================================
def set_tx_power_direct(adar_device, channel_num, gain_val, bypass_attn):
    """Bypasses driver limits to directly write the 8-bit gain/attenuator register."""
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def read_adar_adc(adar_device, adc_channel=4):
    """
    Reads the raw 8-bit ADC inside the ADAR1000.
    Channels: 0=DET1, 1=DET2, 2=DET3, 3=DET4, 4=Temperature
    """
    try:
        # Register 0x32 Bits: [7] Start ADC, [2:0] Channel Select
        adc_cmd = 0x80 | (adc_channel & 0x07)
        adar_device._ctrl.reg_write(0x032, adc_cmd)
        time.sleep(0.005) # Allow 5ms for conversion
        return adar_device._ctrl.reg_read(0x033)
    except:
        return 0

# ==========================================
# 3. MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    
    # --------------------------------------------------
    # A. CONNECT VNA
    # --------------------------------------------------
    print(f"Connecting to VNA at {VNA_IP_ADDRESS}...")
    rm = pyvisa.ResourceManager('@py')
    resource_string = f"TCPIP0::{VNA_IP_ADDRESS}::5025::SOCKET"
    
    try:
        inst = rm.open_resource(resource_string)
        inst.read_termination = '\n'
        inst.write_termination = '\n'
        inst.timeout = 2000
        
        idn_str = inst.query("*IDN?")
        manufacturer, model, serial, firmware = idn_str.split(',')
        
        model_map = {
            "N9021B": "MXA Signal Analyser",
            "M9484C": "VXG Signal Generator",
            "N5227B": "PNA Network Analyser",
            "MSOV164A": "Mixed Signal Oscilloscope"
        }
        equipment_name = model_map.get(model, model)
        print(f"VNA Connected: {manufacturer} {model}")
        
    except pyvisa.errors.VisaIOError as e:
        sys.exit(f"VISA Communication Error: {e}")

    # --------------------------------------------------
    # B. CONNECT ADAR1000
    # --------------------------------------------------
    print("Connecting to local ZCU102 IIO context...")
    try:
        device = adi.adar1000(uri="local:", chip_id="csb1_chip1", 
                              array_element_map=[[1, 2, 3, 4]], 
                              channel_element_map=[2, 1, 4, 3])
        device.mode = TEST_MODE.lower()
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000: {e}")

    # Ensure RF is off globally before starting
    scpi_write(inst, "OUTP OFF")

    # --------------------------------------------------
    # C. CALIBRATION SETUP
    # --------------------------------------------------
    target_idx = 0  # 0 = CH1
    ch_num = target_idx + 1
    
    # Turn off all channels first to isolate
    for i, c in enumerate(device.channels):
        c.tx_enable = False
        c.pa_bias_on = 0.0
        c.tx_phase = 0
        set_tx_power_direct(device, i + 1, 0x00, False)
        
    target_channel = device.channels[target_idx]
    target_channel.tx_enable = True
    target_channel.pa_bias_on = -1.1
    fixed_attenuation_bypass = True  # True = Max Power, False = 15dB Drop inserted

    # Generate Sweep Lists (Support for float steps)
    gains = list(range(0, 128, 20))    # 0, 20, 40 ... 127
    
    # Phase loop setup (0 to 180 in 11.2 degree steps as an example)
    phases = []
    p = 0.0
    while p <= 180:
        phases.append(p)
        p += 11.2
        
    total_iterations = len(gains) * len(phases)
    hold_time = 0.5 # Delay for RF stabilization
    
    # --------------------------------------------------
    # D. CSV SETUP
    # --------------------------------------------------
    results_dir = r"Beamformer_Results"
    os.makedirs(results_dir, exist_ok=True)

    file_number = 1
    while os.path.exists(os.path.join(results_dir, f"{BASE_NAME}_{TEST_MODE}_{file_number:03d}.csv")):
        file_number += 1
    file_name = os.path.join(results_dir, f"{BASE_NAME}_{TEST_MODE}_{file_number:03d}.csv")

    start_time = datetime.now()

    with open(file_name, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Date", start_time.strftime("%Y-%m-%d")])
        writer.writerow(["Start Time", start_time.strftime("%H:%M:%S")])
        writer.writerow(["Instrument Manufacturer", manufacturer])
        writer.writerow(["Instrument Name", equipment_name])
        writer.writerow(["Instrument Model", model])
        writer.writerow(["Instrument Sr. no.", serial])
        writer.writerow(["Instrument Firmware", firmware])
        writer.writerow(["LAB Temperature", f"{LAB_TEMP} °C"])
        writer.writerow(["Test Engineer", ENGINEER])
        writer.writerow([])
        writer.writerow([
            "Element No.", "Frequency (MHz)", "MODE", "SET Gain (0-127)", "SET Phase (deg)", 
            "Meas. Gain(dB)", "Meas. Phase(deg)", "15dB Attenuation State", 
            "Input Power (dBm)", "Output Power (dBm)", "Output Coupled Power (dBm)", 
            "DUT Temperature (°C)", "ADC Detector Raw", "Measured Voltage(V)", "Measured Current(A)"
        ])
        file.flush()
        
        # --------------------------------------------------
        # E. THE MEASUREMENT LOOP
        # --------------------------------------------------
        try:
            with tqdm(total=total_iterations, desc="Beamformer Calibration", unit="pt", colour="blue", ncols=120) as pbar:
                for gain in gains:
                    # Clamp gain safely
                    if gain > 127: gain = 127
                    
                    for phase in phases:
                        
                        # 1. APPLY ADAR HARDWARE SETTINGS
                        set_tx_power_direct(device, ch_num, gain, fixed_attenuation_bypass)
                        target_channel.tx_phase = phase
                        device.latch_tx_settings()
                        
                        # 2. TURN ON RF & STABILIZE
                        scpi_write(inst, "OUTP ON")
                        time.sleep(hold_time) 
                        
                        # 3. SET FREQUENCY BAND & READ VNA MARKERS (10 GHz Target)
                        test_freq = 10e9 # 10 GHz
                        set_marker_freq(inst, trace_no=TR_GAIN, marker_no=1, freq_hz=test_freq)
                        _, meas_gain = read_marker(inst, trace_no=TR_GAIN, marker_no=1)
                        
                        set_marker_freq(inst, trace_no=TR_PHASE, marker_no=1, freq_hz=test_freq)
                        _, meas_phase = read_marker(inst, trace_no=TR_PHASE, marker_no=1)
                        
                        set_marker_freq(inst, trace_no=TR_PIN, marker_no=1, freq_hz=test_freq)
                        _, in_pwr = read_marker(inst, trace_no=TR_PIN, marker_no=1)
                        
                        set_marker_freq(inst, trace_no=TR_POUT, marker_no=1, freq_hz=test_freq)
                        _, out_pwr = read_marker(inst, trace_no=TR_POUT, marker_no=1)
                        
                        # 4. GET SYSTEM/ADC DIAGNOSTICS
                        cupl_pwr = "N/A" # Fill if using a separate coupled trace
                        
                        # Fetch ADAR internal temp in Celsius
                        try:
                            dut_temp = f"{float(device.temperature) / 1000.0:.1f}"
                        except:
                            dut_temp = "ERR"
                            
                        # Fetch raw ADC value for Power Detector 1 (Channel 0)
                        adc_raw = read_adar_adc(device, adc_channel=0)
                        
                        # 5. TURN OFF RF TO PREVENT OVERHEATING
                        scpi_write(inst, "OUTP OFF")
                        
                        # 6. LOG TO CSV
                        att_state = "Bypassed" if fixed_attenuation_bypass else "Inserted"
                        element = f"CH{ch_num}"
                        freq_mhz = test_freq / 1e6
                        meas_voltage = 5.0   # Placeholder for external multimeter integration
                        meas_current = 0.350 # Placeholder for external multimeter integration
                        
                        writer.writerow([
                            element,
                            freq_mhz,
                            TEST_MODE,
                            gain,
                            f"{phase:.1f}",
                            f"{meas_gain:.2f}",
                            f"{meas_phase:.2f}",
                            att_state,
                            f"{in_pwr:.2f}",
                            f"{out_pwr:.2f}",
                            cupl_pwr,
                            dut_temp,
                            adc_raw,
                            meas_voltage,
                            meas_current
                        ])
                        file.flush()
                        
                        # 7. UPDATE STATUS BAR
                        pbar.update(1)

        except KeyboardInterrupt:
            print("\nMeasurement Stopped by User. (RF safely turning off...)")

        finally:
            # Ensure RF is disabled if script crashes or ends
            try:
                scpi_write(inst, "OUTP OFF")
            except:
                pass

            # Safe ADAR Power Down
            target_channel.tx_enable = False
            target_channel.pa_bias_on = 0.0
            set_tx_power_direct(device, ch_num, 0x00, False)
            device.latch_tx_settings()

            if 'inst' in locals():
                inst.close()
            print("\nInstrument connections safely closed.")

        # Append Summary to CSV
        end_time = datetime.now()
        duration = round((end_time - start_time).total_seconds(), 2)
        writer.writerow([])
        writer.writerow(["End Time", end_time.strftime("%H:%M:%S")])
        writer.writerow(["Duration (sec)", duration])
        
    print(f"\nCSV saved to: {file_name}")
