import adi
import os
import csv
import sys
import time
import pyvisa
from datetime import datetime
from tqdm import tqdm
from equipment import PNA

# ==========================================
# 0. SETUP & PARAMETERS
# ==========================================
enginner = "Mayank Sisodiya"
PNA_IP = "192.168.200.104"  # Equipment IP address

#Test results folder and file
folder_name = "Beamformer_Results"
result_file = "Beamformer_calibration"

#DUT Settings
test_mode = "TX"                  # "TX" or "RX "
element = "1_1"     # adar1000_csb[CELL_no.][Channel_no.]
          
# DUT Gain and Phase range
gains = range(0, 128, 120)         # 0,10,...127
phases = range(0, 181, 100)        # 0,1,...180
fixed_attenuation_15dB = "enable" # enable or disable

total_iterations = len(gains) * len(phases)

# Marker and Trace settings
marker_frequency_MHz = [9975,10000,10025]  # [Start_marker,Center_marker,Stop_marker] in MHz
gain_trace = 1
phase_trace = 2
output_pwr_trace =3

# --------------------------------------------------
# A. CONNECT VNA
# --------------------------------------------------
print(f"Connecting to VNA at {PNA_IP}...")

try:
    pna = PNA(PNA_IP)

except pyvisa.errors.VisaIOError as e:
    sys.exit(f"VISA Communication Error: {e}")

#Equipment Details
equipment_manufacturer = pna.get_idn()["manufacturer"]
equipment_model  = pna.get_idn()["model"]
equipment_name  = pna.get_idn()["name"]
equipment_sr_no = pna.get_idn()["serial"]
equiment_firmware = pna.get_idn()["firmware"]
lab_temp = 25

print(f"PNA Connected: {equipment_manufacturer} {equipment_model}")
 
# Create Results folder if it doesn't exist
results_dir = folder_name
os.makedirs(results_dir, exist_ok=True)

# Create unique CSV filename

file_number = 1
while os.path.exists(os.path.join(results_dir,f"{result_file}_{test_mode}_{file_number:03d}.csv")):
    file_number += 1
 
file_name = os.path.join(results_dir,f"{result_file}_{test_mode}_{file_number:03d}.csv")
#file_name = f"{base_name}_{Test_Mode}_{file_number:03d}.csv"

# Start time
start_time = datetime.now()

# Create CSV
with open(file_name, "w", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["Date", start_time.strftime("%Y-%m-%d")])
    writer.writerow(["Start Time", start_time.strftime("%H:%M:%S")])
    writer.writerow(["Instrument Manufacturer",equipment_manufacturer])
    writer.writerow(["Instrument Name",equipment_name])
    writer.writerow(["Instrument Model",equipment_model])
    writer.writerow(["Instrument Sr. no.",equipment_sr_no])
    writer.writerow(["Instrument Firmware.",equiment_firmware])
    writer.writerow(["LAB Temrapture",f"{lab_temp},°C"])
    writer.writerow(["Test Engineer",enginner])
    writer.writerow([])
    writer.writerow([
        "Element No.",
        "Frequency (MHz)",
        "MODE",
        "SET Gain (dB)",
        "SET Phase (deg)",
        "Meas. Gain(dB)",
        "Meas. Phase(deg)",
        "15dB Attenuation State",
        "Input Power (dBm)",
        "Output Power (dBm)",
        "Output Coupled Power (dBm)",
        "DUT Temprature (°C)",
        "Measured Voltage(V)",
        "Measured Current(A)"
    ])

# Hardware Register Maps
TX_GAIN_REGS = {1: 0x01C, 2: 0x01D, 3: 0x01E, 4: 0x01F}

fixed_att_15dB ={"disable":True, "enable": False}[fixed_attenuation_15dB.lower()]
# ==========================================
# 1. INSTRUMENT PRESET and LOAD CALIBARTION
# ==========================================
pna.recall_user_preset()
time.sleep(1)

pna.load_calibration(r"D:\Cal_file\2port_cal_9.5G_10.5G_1.csa")
time.sleep(1)

# ==========================================
# 2. ADAR1000 HARDWARE FUNCTIONS
# ==========================================
def set_tx_power_direct(adar_device, channel_num, gain_val, bypass_attn):
    reg_addr = TX_GAIN_REGS[channel_num]
    raw_val = int(gain_val) & 0x7F
    if bypass_attn:
        raw_val |= 0x80
    adar_device._ctrl.reg_write(reg_addr, raw_val)

def read_adar_temperature(adar_device):
    """
    Directly commands the ADAR1000 internal ADC to read Channel 4 (Temperature).
    Converts the raw decimal back to Celsius using datasheet specs:
    Nominal at 25C = 145. Slope = 0.8 LSB/C.
    """
    try:
        raw_adc = device.temperature
        # Formula: Temp = 20 + ((Raw - 145) / 0.8)
        calc_temp = 20.0 + ((raw_adc - 145) / 0.8)
        return f"{calc_temp:.1f}"
    except:
        return "ERR"

def read_adar_cupled_pwr(adar_device):
    """
    Directly commands the ADAR1000 internal ADC to read Channel 4 (Temperature).
    Converts the raw decimal back to Celsius using datasheet specs:
    Nominal at 25C = 145. Slope = 0.8 LSB/C.
    """
    try:
        raw_adc = device.detector_power
        # Formula: Temp = 20 + ((Raw - 145) / 0.8)
        #calc_temp = 20.0 + ((raw_adc - 145) / 0.8)
        return f"{raw_adc:.1f}"
    except:
        return "ERR"

# ==========================================
# 3. MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    
   # --------------------------------------------------
    # B. CONNECT ADAR1000
    # --------------------------------------------------
    print("Connecting to local ZCU102 IIO context...")
    try:
        device = adi.adar1000(uri="ip:analog.local", chip_id="adar1000_csb_"+ element, 
                              array_element_map=[[1, 2, 3, 4]], 
                              channel_element_map=[2, 1, 4, 3])
        device.mode = test_mode.lower()
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000: {e}")

    # Ensure RF is off globally before starting
    pna.rf_off()

    # --------------------------------------------------
    # C. CALIBRATION SETUP
    # --------------------------------------------------
    target_idx = 0  # 0 = CH1
    ch_num = target_idx + 1
    
    for i, c in enumerate(device.channels):
        c.tx_enable = False
        c.pa_bias_on = 0.0
        c.tx_phase = 0
        set_tx_power_direct(device, i + 1, 0x00, False)
        
    target_channel = device.channels[target_idx]
    target_channel.tx_enable = True
    target_channel.pa_bias_on = -1.1
    fixed_attenuation_bypass = fixed_att_15dB 

    hold_time = 0.5
    
        # --------------------------------------------------
        # E. THE MEASUREMENT LOOP
        # --------------------------------------------------
        
    try:
        with tqdm(total=total_iterations,desc="Beamformer Calibration",unit="pt", colour="green", ncols=120) as pbar:
            
            pna.set_rf_power(-28)
            
            for gain in gains:
                
                pna.set_marker(trace_no=1,marker_no=1,freq_hz=10e9)     # M1: 10 GHz
                pna.set_marker(trace_no=1,marker_no=2,freq_hz=9.975e9)  # M2: 9.975 GHz
                pna.set_marker(trace_no=1,marker_no=3,freq_hz=10.025e9) # M3: 10.025 GHz
                
                pna.set_marker(trace_no=2,marker_no=1,freq_hz=10e9)     # M1: 10 GHz
                pna.set_marker(trace_no=2,marker_no=2,freq_hz=9.975e9)  # M2: 9.975 GHz
                pna.set_marker(trace_no=2,marker_no=3,freq_hz=10.025e9) # M3: 10.025 GHz
                
                pna.set_marker(trace_no=3,marker_no=1,freq_hz=10e9)     # M1: 10 GHz
                pna.set_marker(trace_no=3,marker_no=2,freq_hz=9.975e9)  # M2: 9.975 GHz
                pna.set_marker(trace_no=3,marker_no=3,freq_hz=10.025e9) # M3: 10.025 GHz
                
                for phase in phases:
                    
                    # 1. APPLY ADAR HARDWARE SETTINGS
                    set_tx_power_direct(device, ch_num, gain, fixed_att_15dB)
                    target_channel.tx_phase = phase
                    device.latch_tx_settings()
                    time.sleep(hold_time)
                    # 2. TURN ON RF & STABILIZE
                    pna.rf_on()
                    
                    # 3. READ VNA MARKERS
                    freq_1, meas_gain_1 = pna.read_marker(trace_no=1,marker_no=1)
                    freq_2, meas_gain_2 = pna.read_marker(trace_no=1,marker_no=2)
                    freq_3, meas_gain_3 = pna.read_marker(trace_no=1,marker_no=3)
                    
                    freq_1, meas_phase_1 = pna.read_marker(trace_no=2,marker_no=1)
                    freq_2, meas_phase_2 = pna.read_marker(trace_no=2,marker_no=2)
                    freq_3, meas_phase_3 = pna.read_marker(trace_no=2,marker_no=3)
                    
                    freq_1, meas_power_1 = pna.read_marker(trace_no=3,marker_no=1)
                    freq_2, meas_power_2 = pna.read_marker(trace_no=3,marker_no=2)
                    freq_3, meas_power_3 = pna.read_marker(trace_no=3,marker_no=3)
                    
                    time.sleep(hold_time)
                    in_pwr=pna.get_rf_power()
                    
                    # 4. READ LIVE TEMPERATURE
                    dut_temp = read_adar_temperature(device)
                    #print("Reading",i,"DUT Temprature:",dut_temp)
                    time.sleep(0.1)
                        
                    # 5. TURN OFF RF 
                    pna.rf_off()
                    time.sleep(hold_time)
                    
                    set_gain = gain
                    time.sleep(0.1)
                    
                    set_phase = phase
                    time.sleep(0.1)
                    
                    att_state = fixed_attenuation_15dB
                    time.sleep(0.1)                        

                    cupl_pwr = read_adar_cupled_pwr(device)
                    print(dir(device))
                    time.sleep(0.1)                        

                    meas_voltage = 12.5      # Replace with actual reading
                    time.sleep(0.1)

                    meas_current = 0.450     # Replace with actual reading
                    time.sleep(0.1)

                    # Write result immediately

                    with open(file_name, "a", newline="") as file:
                        writer = csv.writer(file)
                        writer.writerow([
                            element,
                            (freq_1/10e5),
                            test_mode,
                            set_gain,
                            set_phase,
                            (round(meas_gain_1,2)),
                            (round(meas_phase_1,2)),
                            att_state,
                            in_pwr,
                            (round(meas_power_1,2)),
                            cupl_pwr,
                            dut_temp,
                            meas_voltage,
                            meas_current
                        ])
                        writer.writerow([
                            element,
                            (freq_2/10e5),
                            test_mode,
                            set_gain,
                            set_phase,
                            (round(meas_gain_2,2)),
                            (round(meas_phase_2,2)),
                            att_state,
                            in_pwr,
                            (round(meas_power_2,2)),
                            cupl_pwr,
                            dut_temp,
                            meas_voltage,
                            meas_current
                        ])
                        writer.writerow([
                            element,
                            (freq_3/10e5),
                            test_mode,
                            set_gain,
                            set_phase,
                            (round(meas_gain_3,2)),
                            (round(meas_phase_3,2)),
                            att_state,
                            in_pwr,
                            (round(meas_power_3,2)),
                            cupl_pwr,
                            dut_temp,
                            meas_voltage,
                            meas_current
                        ])
                        file.flush()
                    # Update progress bar
                    pbar.update(1)
                    

    except KeyboardInterrupt:
        pna.rf_off()
        pna.close()
        print("\nMeasurement Stopped by User. (RF safely turning off...)")


    finally:
        try:
            pna.rf_off()
        except:
            pass

        target_channel.tx_enable = False
        target_channel.pa_bias_on = 0.0
        set_tx_power_direct(device, ch_num, 0x00, False)
        device.latch_tx_settings()

        if 'pna' in locals():
            pna.close()
        print("\nInstrument connections safely closed.")

        
    # End time
    end_time = datetime.now()
    duration = round((end_time - start_time).total_seconds(), 2)
         
    # Append summary
    with open(file_name, "a", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([])
        writer.writerow(["End Time", end_time.strftime("%H:%M:%S")])
        writer.writerow(["Duration (sec)", duration])

    print(f"\nCSV saved: {file_name}")
