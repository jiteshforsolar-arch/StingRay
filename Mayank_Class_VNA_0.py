import os
import csv
import time
from datetime import datetime
from tqdm import tqdm
import pyvisa
 
 
# Force PyVISA to use the pure-Python implementation backend
rm = pyvisa.ResourceManager('@py')
 
# TCPIP resource string format: TCPIP::<IP_ADDRESS>::<PORT>::SOCKET
# Example: IP 192.168.1.100 on raw socket port 5025
resource_string = "TCPIP0::192.168.200.104::5025::SOCKET"          #Equipment IP address
 
try:
    # Open the socket connection
    inst= rm.open_resource(resource_string)
    # CRITICAL: Raw sockets require explicit termination characters to know when a message ends
    inst.read_termination = '\n'
    inst.write_termination = '\n'
    # Set communication timeout (in milliseconds)
    inst.timeout = 500
    # Query the instrument identification string (*IDN?)
    manufacturer, model, serial, firmware =inst.query("*IDN?").split(',')
 
except pyvisa.errors.VisaIOError as e:
    print(f"VISA Communication Error: {e}")
    raise
 
 
#finally:
#    if 'inst' in locals():
#       inst.close()
 
model_map ={
    "N9021B": "MXA Signal Analyser",
    "M9484C": "VXG Signal Generator",
    "N5227B": "PNA Network Analyser",
    "MSOV164A": "Mixed Siganl Oscilloscope",
}
 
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
    print(f"TX>>>{cmd}")
    vna.write(cmd)
    check_scpi_error(vna)
 
def scpi_query(vna, cmd):
    "Execute SCPI query and check for error"
    print(f"TX>>>{cmd}")
    response =vna.query(cmd)
    print(f"RX<<<{response}")
    check_scpi_error(vna)
    return response.strip()
 
def set_marker_freq(vna, trace_no, marker_no, freq_hz):
    """Set marker frequency on specified trace."""
    scpi_write(vna, f"CALC:PAR:MNUM {trace_no}")
    scpi_write(vna, f"CALC:MARK{marker_no}:STAT ON")
    scpi_write(vna, f"CALC:MARK{marker_no}:X {freq_hz}")
 
def read_marker(vna, trace_no, marker_no):
    """Read marker frequency and measurement value."""
    scpi_write(vna, f"CALC:PAR:MNUM {trace_no}")
    freq = float(scpi_query(vna, f"CALC:MARK{marker_no}:X?"))
    y_data = scpi_query(vna,f"CALC:MARK{marker_no}:Y?")
    values = [float(x) for x in y_data.split(",")]
    return {"frequency": freq,"value": values}
 

#Equipment Details
equipment_manufacturer = manufacturer
equipment_model  = model
equipment_name  = model_map.get(model,model)
equipment_sr_no = serial
equiment_firmware = firmware
LAB_temp = 25
Enginner = "Mayank Sisodiya"
#DUT setup
Test_Mode= "TX"   # TX or RX
# DUT Gain and Phase range
gains = range(0, 128, 120)         # 0,10,...127
phases = range(0, 181, 100)        # 0,1,...180
Fixed_anttenution_15dB = "enable" # enable or disable
total_iterations = len(gains) * len(phases)
# Create Results folder if it doesn't exist
results_dir = r"Beamformer_Results"
os.makedirs(results_dir, exist_ok=True)
 
# Create unique CSV filename
base_name = "Beamformer_calibration"                     #File_name
file_number = 1
while os.path.exists(os.path.join(results_dir,f"{base_name}_{Test_Mode}_{file_number:03d}.csv")):
    file_number += 1
file_name = os.path.join(results_dir,f"{base_name}_{Test_Mode}_{file_number:03d}.csv")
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
    writer.writerow(["LAB Temrapture",f"{LAB_temp},°C"])
    writer.writerow(["Test Engineer",Enginner])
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
    # Main progress bar
try:
    #measurmet loop
       with tqdm(total=total_iterations,desc="Beamformer Calibration",unit="pt", colour="blue", ncols=180) as pbar:
        for gain in gains:
            for phase in phases:
                # --------------------------------------------------
 
                # Youmeas_gainr measurement code goes here
 
                # --------------------------------------------------
 
                set_marker_freq(inst,trace_no=2,marker_no=1,freq_hz=10e9)
                freq_1, meas_gain_1 = read_marker(inst,trace_no=2,marker_no=1)
                set_marker_freq(inst,trace_no=2,marker_no=2,freq_hz=9.975e9)
                freq_2, meas_gain_2 = read_marker(inst,trace_no=2,marker_no=1)
                set_marker_freq(inst,trace_no=2,marker_no=3,freq_hz=10.025e9)
                freq_3, meas_gain_3 = read_marker(inst,trace_no=2,marker_no=1)
 
                set_marker_freq(inst,trace_no=5,marker_no=1,freq_hz=10e9)
                freq_4, meas_phase_1 = read_marker(inst,trace_no=5,marker_no=1)
                set_marker_freq(inst,trace_no=5,marker_no=2,freq_hz=9.975e9)
                freq_5, meas_phase_2 = read_marker(inst,trace_no=5,marker_no=1)
                set_marker_freq(inst,trace_no=5,marker_no=3,freq_hz=10.025e9)
                freq_6, meas_phase_3 = read_marker(inst,trace_no=5,marker_no=1)
 
 
                print(f"Frequency : {data['frequency']} Hz")
                print(f"Value: {data['value']}")
 
                element ="1_1"
                time.sleep(0.1)
 
                #freq = 10000 # MHz
                #time.sleep(0.1)h
 
                mode = Test_Mode
                time.sleep(0.1)
 
                set_gain = gain
                time.sleep(0.1)
 
                set_phase =phase
                time.sleep(0.1)
 
                #meas_gain ="PNA_read_Gain"
                #time.sleep(0.1)
 
                meas_phase="PNA_read_Phase"
                time.sleep(0.1)
 
                att_state = Fixed_anttenution_15dB
                time.sleep(0.1)
 
                in_pwr = "PNA_read_input_power"
                time.sleep(0.1)
 
                out_pwr = "PNA_read_output_power"
                time.sleep(0.1)
 
                cupl_pwr = "DUT_read_Cupled_power"
                time.sleep(0.1)
 
                dut_temp = "DUT_read_temp"
                time.sleep(0.1)
 
                meas_voltage = 12.5      # Replace with actual reading
                time.sleep(0.1)
 
                meas_current = 0.450     # Replace with actual reading
                time.sleep(0.1)
 
                timestamp = datetime.now().strftime("%H:%M:%S")
                # Write result immediately
 
                writer.writerow([
                    element,
                    freq,
                    mode,
                    set_gain,
                    set_phase,
                    meas_gain,
                    meas_phase,
                    att_state,
                    in_pwr,
                    out_pwr,
                    cupl_pwr,
                    dut_temp,
                    meas_voltage,
                    meas_current
                ])
                file.flush()
                # Update progress bar
                pbar.update(1)
 
except KeyboardInterrupt:
    print("\nMeasurement Stopped by User.")
 
finally:
    if 'inst' in locals():
        inst.close()
    print("Instrument connection closed")
# End time
 
 
end_time = datetime.now()
duration = round(
    (end_time - start_time).total_seconds(), 2
)
# Append summary
with open(file_name, "a", newline="") as file:
    writer = csv.writer(file)
    writer.writerow([])
    writer.writerow(["End Time", end_time.strftime("%H:%M:%S")])
    writer.writerow(["Duration (sec)", duration])
print(f"\nCSV saved: {file_name}")
