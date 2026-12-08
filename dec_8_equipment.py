# ============================================================================
# PROPRIETARY AND CONFIDENTIAL
#
# Copyright (c) 2026 Solar Defence and Aerospace Limited /Elecronics Systems. All rights reserved.
#
# Project    : Pratap Radar
# File       : equipment.py
# Author     : Mayank Sisodiya
# Revision   : Rev 1.0
# Date       : 27-Nov-2026
#
# This source code and associated technical information are proprietary and
# confidential information of Solar Defence and Aerospace Limited /Elecronics Systems. 
# Unauthorized copying, modification, distribution, disclosure, or use is prohibited.
#
# ============================================================================
# Revision History
#
# Rev 1.0 | 27-Nov-2026 | Mayank Sisodiya | Initial release
# Rev 1.1 | DD-MMM-YYYY | Name            | Description of changes
#
# ============================================================================

import pyvisa


# Equipment Name Database
model_map = {
    "N9021B": "MXA Signal Analyzer",
    "M9484C": "VXG Signal Generator",
    "N5227B": "PNA Network Analyzer",
    "MSOV164A": "Mixed Signal Oscilloscope",
}


class SCPIInstrument:

    def __init__(self, resource_string, timeout=5000):

        # Force PyVISA to use the pure-Python implementation backend
        self.rm = pyvisa.ResourceManager('@py')

        # Open the socket connection
        self.inst = self.rm.open_resource(resource_string)

        # CRITICAL: Raw sockets require explicit termination characters to know when a message ends
        self.inst.read_termination = '\n'
        self.inst.write_termination = '\n'

        # Set communication timeout (in milliseconds)
        self.inst.timeout = timeout

    # ---------------------------------------------------------
    # Error Handling
    # ---------------------------------------------------------

    def check_scpi_error(self):

        while True:

            response = self.inst.query("SYST:ERR?").strip()

            code, msg = response.split(",", 1)

            code = int(code)

            if code == 0:
                break

            print(f"[SCPI ERROR] {code}: {msg}")

        return code, msg

    # ---------------------------------------------------------
    # Generic SCPI Commands
    # ---------------------------------------------------------

    def scpi_write(self, cmd):
        "Send SCPI Command and check for error"
        #print(f"TX >>> {cmd}")
        self.inst.write(cmd)
        self.check_scpi_error()

    def scpi_query(self, cmd):
        "Execute SCPI query and check for error"
        #print(f"TX >>> {cmd}")
        response = self.inst.query(cmd).strip()
        #print(f"RX <<< {response}")
        self.check_scpi_error()
        return response

    # ---------------------------------------------------------
    # Identification
    # ---------------------------------------------------------

    def get_idn(self):

        "Get Equipment Details"
        manufacturer, model, serial, firmware = (self.scpi_query("*IDN?").split(","))

        return {
            "manufacturer": manufacturer,
            "model": model,
            "name": model_map.get(model, model),
            "serial": serial,
            "firmware": firmware
        }

    # ---------------------------------------------------------
    # Close Connection
    # ---------------------------------------------------------

    def close(self):

        if self.inst:
            self.inst.close()
            print("Instrument connection closed.")


# =============================================================
# PNA NETWORK ANALYZER
# =============================================================

class PNA(SCPIInstrument):

    def __init__(self,ip_adress,port=5025):
        resource_string = (
            f"TCPIP0::{ip_adress}::{port}::SOCKET"
        )
        
        super().__init__(resource_string)
    
    def preset_instrument(self):
        "Instrument Preset."
        self.scpi_write("SYST:PRES")
        self.scpi_query("*OPC?")
        print("Instrument preset completed.")

    def recall_user_preset(self):
        "Recall the instrument's User Preset."
        self.scpi_write("SYST:UPR")
        self.scpi_query("*OPC?")
        print("User preset recalled.")

    def load_calibration(self, file_path):
        " Load a calibration/state file from instrument "
        self.scpi_write(f'MMEM:LOAD "{file_path}"')
        self.scpi_query("*OPC?")
        print(f"Calibration loaded: {file_path}")

    # ---------------------------------------------------------
    # Marker Functions
    # ---------------------------------------------------------

    def set_marker(self,trace_no,marker_no,freq_hz):
        
        "Set marker frequency on specified trace."
        self.scpi_write(f"CALC:PAR:MNUM {trace_no}")
        self.scpi_write(f"CALC:MARK{marker_no}:STAT ON")
        self.scpi_write(f"CALC:MARK{marker_no}:X {freq_hz}")

    def read_marker(self,trace_no,marker_no):

        "Read marker frequency and measurement value."
        self.scpi_write(f"CALC:PAR:MNUM {trace_no}")
        freq = float(self.scpi_query(f"CALC:MARK{marker_no}:X?"))

        y_data = self.scpi_query(f"CALC:MARK{marker_no}:Y?")

        values = [
            float(x)
            for x in y_data.split(",")
        ]

        # Return frequency and first measurement value
        return freq, values[0]       

    # ---------------------------------------------------------
    # RF Control (Only if supported)
    # ---------------------------------------------------------

    def rf_state(self):

        return bool(int(self.scpi_query("OUTP?")))

    def set_rf_power(self,power_dbm):

        self.rf_off()
        self.scpi_write(f"SOUR:POW {power_dbm}")

    def get_rf_power(self):

        return float(self.scpi_query("SOUR:POW?"))

    def rf_on(self):

        self.scpi_write("OUTP ON")
        self.rf_state()

    def rf_off(self):

        self.scpi_write("OUTP OFF")
        self.rf_state()
