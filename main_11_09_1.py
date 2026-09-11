import os
import csv
import sys
import time
from datetime import datetime
from tqdm import tqdm
from equipment import PNA
from stingray_hardware import StingrayCell

# ==========================================
# 0. SETUP & PARAMETERS
# ==========================================
enginner = "Mayank Sisodiya"
PNA_IP = "192.168.200.104"
ZCU_URI = "ip:analog.local"

# Test results folder and file
folder_name = "Beamformer_Results"
result_file = "Beamformer_calibration"

# DUT Settings
test_mode = "TX"                  
cell_number = "1_1"               # The target Stingray Cell ID
target_idx = 0                    # 0 = Element 1
ch_num = target_idx + 1           # Physical Channel 1
          
# DUT Gain and Phase range
gains = range(0, 128, 120)        
phases = range(0, 181, 100)       
fixed_attenuation_15dB = "enable" 
fixed_att_bypass = {"disable": True, "enable": False}[fixed_attenuation_15dB.lower()]

total_iterations = len(gains) * len(phases)
hold_time = 0.5

# ==========================================
# 1. INITIALIZE HARDWARE
# ==========================================
if __name__ == "__main__":
    
    # A. CONNECT VNA
    print(f"Connecting to VNA at {PNA_IP}...")
    try:
        pna = PNA(PNA_IP)
    except Exception as e:
        sys.exit(f"VISA Communication Error: {e}")

    eq_details = pna.get_idn()
    print(f"PNA Connected: {eq_details['manufacturer']} {eq_details['model']}")
    
    # B. CONNECT STINGRAY CELL
    print(f"Connecting to Stingray Cell {cell_number} via {ZCU_URI}...")
    try:
        cell = StingrayCell(uri=ZCU_URI, cell_id=cell_number)
        cell.core.set_mode(test_mode)
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000: {e}")

    # Ensure RF is off globally before starting
    pna.rf_off()

    # C. SETUP STINGRAY ELEMENT FOR TEST
    # Safely disable 3 elements and bias up the 1 target element
    cell.setup_single_tx_element(target_idx)
    
    # D. SETUP VNA MARKERS
    pna.recall_user_preset()
    time.sleep(1)
    
    # Pre-configure VNA Markers to save loop time
    for tr in [1, 2, 3]:
        pna.set_marker(trace_no=tr, marker_no=1, freq_hz=10e9)      # M1: 10 GHz
        pna.set_marker(trace_no=tr, marker_no=2, freq_hz=9.975e9)   # M2: 9.975 GHz
        pna.set_marker(trace_no=tr, marker_no=3, freq_hz=10.025e9)  # M3: 10.025 GHz

    # E. PREPARE CSV FILE
    os.makedirs(folder_name, exist_ok=True)
    file_number = 1
    while os.path.exists(os.path.join(folder_name, f"{result_file}_{test_mode}_{file_number:03d}.csv")):
        file_number += 1
    file_name = os.path.join(folder_name, f"{result_file}_{test_mode}_{file_number:03d}.csv")

    start_time = datetime.now()

    with open(file_name, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Date", start_time.strftime("%Y-%m-%d")])
        writer.writerow(["Start Time", start_time.strftime("%H:%M:%S")])
        writer.writerow(["Instrument Model", eq_details['model']])
        writer.writerow(["Test Engineer", enginner])
        writer.writerow([])
        writer.writerow([
            "Element No.", "Frequency (MHz)", "MODE", "SET Gain (dB)", "SET Phase (deg)",
            "Meas. Gain(dB)", "Meas. Phase(deg)", "15dB Atten State", "Input Power (dBm)",
            "Output Power (dBm)", "Coupled Power (ADC Raw)", "DUT Temperature (C)",
            "Meas Voltage(V)", "Meas Current(A)"
        ])

        # ==========================================
        # 2. CALIBRATION SWEEP
        # ==========================================
        try:
            with tqdm(total=total_iterations, desc="Beamformer Calibration", unit="pt", colour="green") as pbar:
                
                pna.set_rf_power(-28)
                
                for gain in gains:
                    for phase in phases:
                        
                        # 1. APPLY ADAR HARDWARE SETTINGS
                        cell.core.set_tx_power_direct(ch_num, gain, fixed_att_bypass)
                        cell.core.set_tx_phase(target_idx, phase)
                        cell.core.latch_tx_settings()
                        time.sleep(hold_time)
                        
                        # 2. TURN ON RF & STABILIZE
                        pna.rf_on()
                        time.sleep(hold_time) 
                        
                        # 3. READ VNA MARKERS
                        freq_1, gn_1 = pna.read_marker(trace_no=1, marker_no=1)
                        freq_2, gn_2 = pna.read_marker(trace_no=1, marker_no=2)
                        freq_3, gn_3 = pna.read_marker(trace_no=1, marker_no=3)
                        
                        _, ph_1 = pna.read_marker(trace_no=2, marker_no=1)
                        _, ph_2 = pna.read_marker(trace_no=2, marker_no=2)
                        _, ph_3 = pna.read_marker(trace_no=2, marker_no=3)
                        
                        _, pwr_1 = pna.read_marker(trace_no=3, marker_no=1)
                        _, pwr_2 = pna.read_marker(trace_no=3, marker_no=2)
                        _, pwr_3 = pna.read_marker(trace_no=3, marker_no=3)
                        
                        in_pwr = pna.get_rf_power()
                        
                        # 4. READ INTERNAL ADC DATA
                        dut_temp = cell.core.read_temperature()
                        
                        # Read detector while RF is STILL ON
                        cupl_pwr = cell.core.read_detector_power(ch_num)
                        time.sleep(0.1)
                            
                        # 5. TURN OFF RF FOR THERMAL SAFETY
                        pna.rf_off()
                        time.sleep(hold_time)
                        
                        # 6. LOG DATA
                        att_state = fixed_attenuation_15dB
                        m_v, m_i = 12.5, 0.450 # Replace with PSU actuals
                        
                        # M1 (10 GHz)
                        writer.writerow([cell_number, (freq_1/1e6), test_mode, gain, phase, round(gn_1, 2), round(ph_1, 2), att_state, in_pwr, round(pwr_1, 2), cupl_pwr, dut_temp, m_v, m_i])
                        # M2 (9.975 GHz)
                        writer.writerow([cell_number, (freq_2/1e6), test_mode, gain, phase, round(gn_2, 2), round(ph_2, 2), att_state, in_pwr, round(pwr_2, 2), cupl_pwr, dut_temp, m_v, m_i])
                        # M3 (10.025 GHz)
                        writer.writerow([cell_number, (freq_3/1e6), test_mode, gain, phase, round(gn_3, 2), round(ph_3, 2), att_state, in_pwr, round(pwr_3, 2), cupl_pwr, dut_temp, m_v, m_i])
                        
                        file.flush()
                        pbar.update(1)

        except KeyboardInterrupt:
            pna.rf_off()
            print("\nMeasurement Stopped by User. (RF safely turning off...)")

        finally:
            try:
                pna.rf_off()
                pna.close()
            except:
                pass

            # Safe hardware power-down
            cell.core.set_tx_power_direct(ch_num, 0x00, False)
            cell.core.device.channels[target_idx].tx_enable = False
            cell.core.device.channels[target_idx].pa_bias_on = 0.0
            cell.core.latch_tx_settings()

    end_time = datetime.now()
    with open(file_name, "a", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([])
        writer.writerow(["Duration (sec)", round((end_time - start_time).total_seconds(), 2)])

    print(f"\nCSV saved: {file_name}")
