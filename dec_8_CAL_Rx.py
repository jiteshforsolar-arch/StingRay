# ============================================================================
# PROPRIETARY AND CONFIDENTIAL
#
# Copyright (c) 2026 Solar Defence and Aerospace Limited /Elecronics Systems. All rights reserved.
#
# Project    : Pratap Radar
# File       : CAL_Rx.py
# Author     : Jitesh Nath and Mayank Sisodiya
# Revision   : Rev 1.0
# Date       : 08-Dec-2026
#
# This source code and associated technical information are proprietary and
# confidential information of Solar Defence and Aerospace Limited /Elecronics Systems. 
# Unauthorized copying, modification, distribution, disclosure, or use is prohibited.
#
# ============================================================================
# Revision History
#
# Rev 1.0 | 08-Dec-2026 | Jitesh Nath and Mayank Sisodiya | Initial Rx calibration release
# Rev 1.1 | DD-MMM-YYYY | Name                            | Description of changes
#
# ============================================================================

import os
import csv
import sys
import time
from datetime import datetime
import pyvisa
from tqdm import tqdm

# Import our custom abstraction classes
from equipment import PNA
from hardware import StingrayCell

# ==========================================
# 0. SETUP & PARAMETERS
# ==========================================
engineer = "Mayank Sisodiya"
PNA_IP = "169.254.200.104"   # Equipment IP address

# Test results folder and file
folder_name = "Beamformer_Results"
result_file = "Beamformer_calibration"

# DUT Settings
test_mode = "RX"             # "TX" or "RX"
element = "1_1"              
target_idx = 0               # 0 = CH1, 1 = CH2, etc.
ch_num = target_idx + 1

# DUT Gain and Phase range
#gains = range(0, 128, 100)         
#phases = range(0, 181, 90)
gains = range(30, 100, 30)         
phases = range(0, 181, 45)         
fixed_attenuation_15dB = "enable" 
fixed_att_bool = {"disable": True, "enable": False}[fixed_attenuation_15dB.lower()]

total_iterations = len(gains) * len(phases)

# Power, Marker and Trace settings
pna_pwr_level = -30
marker_frequency_MHz = [9975, 10000, 10025, 9600]
#marker_frequency_MHz = [9600, 9650]
measurement_trace = {
    "Gain": 1,
    "Phase": 2,
    "Output_pwr": 3,
    "Input_return_loss": 4,
    "Output_return_loss": 5,
    "Isolation": 6,
}

# ==========================================
# 1. CONNECT & SETUP INSTRUMENTS
# ==========================================
if __name__ == "__main__":
    # --------------------------------------------------
    # A. CONNECT VNA
    # --------------------------------------------------
    print(f"Connecting to VNA at {PNA_IP}...")
    try:
        pna = PNA(PNA_IP)
    except pyvisa.errors.VisaIOError as e:
        sys.exit(f"VISA Communication Error: {e}")

    # Equipment Details
    idn = pna.get_idn()
    lab_temp = 25
    print(f"PNA Connected: {idn['manufacturer']} {idn['model']}")

    # --------------------------------------------------
    # B. CONNECT Stingray
    # --------------------------------------------------    
    print("Connecting to local ZCU102 IIO context...")
    try:
        cell = StingrayCell(uri="ip:analog.local", cell_id=element)
        cell.core.device.mode = test_mode.lower()
    except Exception as e:
        sys.exit(f"Failed to connect to ADAR1000: {e}")

    # Ensure RF is off globally before starting
    pna.rf_off()
  
    # ==========================================
    # C. INSTRUMENT PRESET and LOAD CALIBRATION
    # ==========================================
    pna.recall_user_preset()
    time.sleep(1)
    pna.load_calibration(r"D:\Cal_file\2port_cal_9.5G_10.5G_2.csa")
    time.sleep(1)
    hold_time = 0.5

    # Initialize Hardware Element for Rx Path
    target_channel = cell.setup_single_rx_element(target_idx)

    # ==========================================
    # D. FILE SETUP
    # ==========================================
    results_dir = folder_name
    os.makedirs(folder_name, exist_ok=True)

    # Create unique CSV filename
    file_number = 1
    while os.path.exists(os.path.join(folder_name, f"{result_file}_{test_mode}_{file_number:03d}.csv")):
        file_number += 1
    
    file_name = os.path.join(folder_name, f"{result_file}_{test_mode}_{file_number:03d}.csv")
    start_time = datetime.now()

    # Create CSV
    with open(file_name, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Date", start_time.strftime("%Y-%m-%d")])
        writer.writerow(["Start Time", start_time.strftime("%H:%M:%S")])
        writer.writerow(["Instrument Manufacturer", idn["manufacturer"]])
        writer.writerow(["Instrument Name", idn["name"]])
        writer.writerow(["Instrument Model", idn["model"]])
        writer.writerow(["Instrument Sr. no.", idn["serial"]])
        writer.writerow(["Instrument Firmware", idn["firmware"]])
        writer.writerow(["LAB Temperature", f"{lab_temp} °C"])
        writer.writerow(["Test Engineer", engineer])
        writer.writerow([])
        writer.writerow([
            "Element No.", "Frequency (MHz)", "MODE", "SET Gain (dB)", "SET Phase (deg)",
            "Current Phase (deg)", "Meas. Gain(dB)", "Meas. Phase(deg)", "Input Return Loss(dB)", "Output Return Loss(dB)",
            "Isolation(dB)", "15dB Attenuation State", "Input Power (dBm)", "Output Power (dBm)",
            "Output Coupled Power (ADC)", "DUT Temperature (°C)", 
            "Measured Voltage(V)", "Measured Current(A)"
        ])

    # ==========================================
    # E. MEASUREMENT LOOP
    # ==========================================
    try:
        with tqdm(total=total_iterations, desc="Beamformer Rx Calibration", unit="pt", colour="green", ncols=100) as pbar:
            
            pna.set_rf_power(pna_pwr_level)

            for meas_name, trace_no in measurement_trace.items():                    
                for marker_no, freq_mhz in enumerate(marker_frequency_MHz, start=1):
                    pna.set_marker(trace_no, marker_no, freq_mhz * 1e6)

            for gain in gains:

                prev_current_phase = None
                
                for phase in phases:
                    
                    meas_freq = []
                    meas_gain = []
                    meas_phase = []
                    meas_power = []
                    meas_input_rl = []
                    meas_output_rl = []
                    meas_isolation = []
                    
                    # 1. APPLY ADAR HARDWARE SETTINGS (Rx Path)
                    cell.core.set_rx_power_direct(ch_num, gain, fixed_att_bool)
                    target_channel.rx_phase = phase
                    cell.core.device.latch_rx_settings()

                    current_phase = target_channel.rx_phase
                    time.sleep(0.1)

                    if current_phase == prev_current_phase:
                        pbar.update(1)
                        continue

                    prev_current_phase = current_phase

                    # 2. TURN ON RF & STABILIZE
                    pna.rf_on()
                    
                    # 3. READ VNA MARKERS
                    for meas_name, trace_no in measurement_trace.items():                    
                        for marker_no, freq_mhz in enumerate(marker_frequency_MHz, start=1):
                            freq, meas_value = pna.read_marker(trace_no, marker_no)
                            
                            if meas_name == "Gain":
                                meas_freq.append(freq)
                                meas_gain.append(meas_value)
                                    
                            if meas_name == "Phase":
                                meas_phase.append(meas_value)

                            if meas_name == "Output_pwr":
                                meas_power.append(meas_value)

                            if meas_name == "Input_return_loss":
                                meas_input_rl.append(meas_value)
                            
                            if meas_name == "Output_return_loss":
                                meas_output_rl.append(meas_value)

                            if meas_name == "Isolation":
                                meas_isolation.append(meas_value)
                    
                    time.sleep(hold_time)
                    in_pwr = pna.get_rf_power()
                    
                    set_gain = gain
                    time.sleep(0.1)
                    
                    set_phase = phase
                    time.sleep(0.1)

                    current_phase = target_channel.rx_phase
                    time.sleep(0.1)
                    
                    att_state = fixed_attenuation_15dB
                    time.sleep(0.1) 
                    
                    # 4. READ INTERNAL ADC (Temp & Coupled Power)
                    dut_temp = cell.core.read_temperature()
                    cupl_pwr = cell.core.read_detector_power(ch_num)
                    
                    # 5. TURN OFF RF FOR THERMAL SAFETY
                    pna.rf_off()
                    time.sleep(hold_time)

                    # Placeholder values for external bench supplies
                    meas_voltage = 12.5      
                    meas_current = 0.450     

                    # 6. LOG RESULTS
                    with open(file_name, "a", newline="") as file:
                        writer = csv.writer(file)
                        for j in range(len(marker_frequency_MHz)):
                            
                            writer.writerow([
                                element,
                                (meas_freq[j] / 10e5),
                                test_mode,
                                set_gain,
                                set_phase,
                                current_phase,
                                (round(meas_gain[j], 2)),
                                (round(meas_phase[j], 2)),
                                (round(meas_input_rl[j], 2)),
                                (round(meas_output_rl[j], 2)),
                                (round(meas_isolation[j], 2)),
                                att_state,
                                in_pwr,
                                (round(meas_power[j], 2)),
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
        except Exception:
            pass

        if 'target_channel' in locals():
            target_channel.rx_enable = False
            target_channel.rx_phase = 0
            cell.core.device.lna_bias_on = 0.0
            try:
                cell.core.device.lna_bias_out_enable = False
            except AttributeError:
                pass
            cell.core.set_rx_power_direct(ch_num, 0x00, False)
            cell.core.device.latch_rx_settings()

        if 'pna' in locals():
            pna.close()
        print("\nInstrument connections safely closed.")

    # Append summary
    end_time = datetime.now()
    duration = round((end_time - start_time).total_seconds(), 2)
         
    with open(file_name, "a", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([])
        writer.writerow(["End Time", end_time.strftime("%H:%M:%S")])
        writer.writerow(["Duration (sec)", duration])

    print(f"\nCSV saved: {file_name}")
