"""
VERS Mesh V2 unified carrier board: the one place that defines parts, nets, placement and roles.

build_kicad_board.py, the BOM/CPL writer, the route checks and the firmware pin check all read
this file, so the PCB, BOM and firmware cannot drift apart again.

Coordinates are millimetres from the board's top-left corner (+x right, +y down), rotation in degrees.
Pin numbers come from KiCad 10's own symbol libraries (RF_Module, Sensor_Motion, Regulator_Linear,
Connector, Transistor_BJT), not from memory.
"""

BOARD_W = 100.0
BOARD_H = 70.0
CORNER_R = 3.0
MOUNT_HOLES = [(4.0, 4.0), (96.0, 4.0), (4.0, 66.0), (96.0, 66.0)]

# ---------------------------------------------------------------------------------------------
# GPIO map (ESP32-C3-WROOM-02). Firmware reads the same table via common/VersBoardPins.h;
# tools/check_pins.py fails if they disagree.
#   Strapping pins: GPIO2 and GPIO8 must be HIGH at reset (10k pull-ups), GPIO9 = BOOT button.
# ---------------------------------------------------------------------------------------------
GPIO_MAP = {
    0:  "VBAT_ADC",    # ADC1_CH0, 100k/33k divider from the 2S pack
    1:  "SOIL_ADC",    # ADC1_CH1: soil v1.2 (Env) OR optional GPS TXD, chosen by solder jumper JP1
    2:  "LORA_RST",    # strap: 10k pull-up keeps it high at reset; Ra-02 RESET
    3:  "IO3_BUZ_TRIG",  # Home: buzzer driver / Env: JSN-SR04T TRIG
    4:  "IO4_SOS_ECHO",  # Home: SOS button (internal pull-up) / Env: JSN-SR04T ECHO via 10k/20k divider
    5:  "I2C_SDA",
    6:  "I2C_SCL",
    7:  "LORA_MISO",
    8:  "STATUS_LED",  # strap: 10k pull-up; LED is active-LOW; LOW also powers the optional GPS (Q2)
    9:  "BOOT_BTN",    # strap: BOOT button to GND, 10k pull-up
    10: "LORA_CS",     # 10k pull-up so the radio stays deselected during boot
    18: "USB_DM",
    19: "USB_DP",
    20: "LORA_MOSI",
    21: "LORA_SCK",
}

# Net classes: (track width mm, clearance mm)
NET_CLASSES = {
    "Power":  (0.50, 0.20),
    "Signal": (0.25, 0.20),
}
POWER_NETS = {"+12V_RAW", "+12V", "VBAT", "VSYS", "+3V3", "+5V_USB", "VBUS", "+5V_ENV", "GND", "GPS_VCC"}

# Roles: which parts each node variant populates (KiCad DNP for the rest).
ROLE_SETS = {
    "COMMON": "JLC PCBA on every board",
    "HOME":   "Home node add-ons (hand-soldered, owned parts)",
    "ENV":    "Environmental outpost add-ons",
    "LORA":   "Ra-02 radio (Env, Extender, Pi Receiver)",
    "BATT":   "Battery power path (Home, Env, Extender)",
    "GPS":    "Optional ATGM336H GPS socket (no role fits it by default; plug a module into any node)",
}
NODE_ROLES = {
    "home":     {"COMMON", "HOME", "BATT"},
    "env":      {"COMMON", "ENV", "LORA", "BATT"},
    "extender": {"COMMON", "LORA", "BATT"},
    "receiver": {"COMMON", "LORA"},  # USB-C powered from the Raspberry Pi
}

KL = "${KICAD10_FOOTPRINT_DIR}"  # marker only; build script resolves library paths

# Each part: ref, value, footprint "Lib:Name", x, y, rot, side, role, {pad: net}, lcsc, note
PARTS = [
    # ----- MCU -----
    dict(ref="U1", value="ESP32-C3-WROOM-02-N4", fp="RF_Module:ESP32-C3-WROOM-02",
         x=43.0, y=19.0, rot=0, role="COMMON", lcsc="C2934560",
         pads={"1": "+3V3", "2": "EN", "3": "IO4_SOS_ECHO", "4": "I2C_SDA", "5": "I2C_SCL",
               "6": "LORA_MISO", "7": "STATUS_LED", "8": "BOOT_BTN", "9": "GND", "10": "LORA_CS",
               "11": "LORA_MOSI", "12": "LORA_SCK", "13": "USB_DM", "14": "USB_DP",
               "15": "IO3_BUZ_TRIG", "16": "LORA_RST", "17": "SOIL_ADC", "18": "VBAT_ADC", "19": "GND"}),
    dict(ref="C1", value="10uF", fp="Capacitor_SMD:C_0603_1608Metric", x=28.5, y=13.5, rot=0,
         role="COMMON", lcsc="C19702", pads={"1": "+3V3", "2": "GND"}),
    dict(ref="C2", value="100nF", fp="Capacitor_SMD:C_0603_1608Metric", x=28.5, y=15.9, rot=0,
         role="COMMON", lcsc="C14663", pads={"1": "+3V3", "2": "GND"}),
    dict(ref="R1", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=18.3, rot=0,
         role="COMMON", lcsc="C25804", pads={"1": "+3V3", "2": "EN"}),
    dict(ref="C3", value="1uF", fp="Capacitor_SMD:C_0603_1608Metric", x=28.5, y=20.7, rot=0,
         role="COMMON", lcsc="C15849", pads={"1": "EN", "2": "GND"}),
    dict(ref="SW1", value="RESET", fp="Button_Switch_SMD:SW_SPST_PTS645Sx43SMTR92", x=52.0, y=64.0, rot=0,
         role="COMMON", lcsc="C221929", pads={"1": "EN", "2": "GND"}),
    dict(ref="SW2", value="BOOT", fp="Button_Switch_SMD:SW_SPST_PTS645Sx43SMTR92", x=64.0, y=64.0, rot=0,
         role="COMMON", lcsc="C221929", pads={"1": "BOOT_BTN", "2": "GND"}),
    dict(ref="R2", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=30.3, rot=0,
         role="COMMON", lcsc="C25804", pads={"1": "+3V3", "2": "BOOT_BTN"}),
    dict(ref="R3", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=27.9, rot=0,
         role="COMMON", lcsc="C25804", pads={"1": "+3V3", "2": "STATUS_LED"}),
    dict(ref="R4", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=58.0, y=21.0, rot=0,
         role="COMMON", lcsc="C25804", pads={"1": "+3V3", "2": "LORA_RST"}),
    dict(ref="R5", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=58.0, y=23.5, rot=0,
         role="COMMON", lcsc="C25804", pads={"1": "+3V3", "2": "LORA_CS"}),

    # ----- USB-C (5 V in for flashing and the Pi receiver) -----
    dict(ref="J1", value="USB-C 16P", fp="Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal",
         x=4.0, y=21.0, rot=270, role="COMMON", lcsc="C2765186",
         pads={"A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "SH": "GND",
               "A4": "VBUS", "A9": "VBUS", "B4": "VBUS", "B9": "VBUS",
               "A5": "CC1", "B5": "CC2", "A6": "USB_DP", "B6": "USB_DP", "A7": "USB_DM", "B7": "USB_DM"}),
    dict(ref="R6", value="5.1k", fp="Resistor_SMD:R_0603_1608Metric", x=10.5, y=16.0, rot=90,
         role="COMMON", lcsc="C23186", pads={"1": "CC1", "2": "GND"}),
    dict(ref="R7", value="5.1k", fp="Resistor_SMD:R_0603_1608Metric", x=10.5, y=26.0, rot=90,
         role="COMMON", lcsc="C23186", pads={"1": "CC2", "2": "GND"}),
    # D_SMA pad 1 = cathode
    dict(ref="D1", value="SS34", fp="Diode_SMD:D_SMA", x=13.0, y=8.0, rot=0,
         role="COMMON", lcsc="C8678", pads={"1": "+5V_USB", "2": "VBUS"}),
    dict(ref="U2", value="AP2112K-3.3", fp="Package_TO_SOT_SMD:SOT-23-5", x=21.0, y=8.0, rot=0,
         role="COMMON", lcsc="C51118",
         pads={"1": "+5V_USB", "2": "GND", "3": "+5V_USB", "4": "", "5": "+3V3"}),
    dict(ref="C4", value="1uF", fp="Capacitor_SMD:C_0603_1608Metric", x=17.5, y=11.5, rot=90,
         role="COMMON", lcsc="C15849", pads={"1": "+5V_USB", "2": "GND"}),
    dict(ref="C5", value="1uF", fp="Capacitor_SMD:C_0603_1608Metric", x=24.5, y=11.5, rot=90,
         role="COMMON", lcsc="C15849", pads={"1": "+3V3", "2": "GND"}),

    # ----- Battery voltage sense -----
    dict(ref="R8", value="100k", fp="Resistor_SMD:R_0603_1608Metric", x=58.0, y=13.5, rot=0,
         role="COMMON", lcsc="C25803", pads={"1": "VBAT", "2": "VBAT_ADC"}),
    dict(ref="R9", value="33k", fp="Resistor_SMD:R_0603_1608Metric", x=58.0, y=16.0, rot=0,
         role="COMMON", lcsc="C4216", pads={"1": "VBAT_ADC", "2": "GND"}),
    dict(ref="C6", value="100nF", fp="Capacitor_SMD:C_0603_1608Metric", x=58.0, y=18.5, rot=0,
         role="COMMON", lcsc="C14663", pads={"1": "VBAT_ADC", "2": "GND"}),

    # ----- IMU (SC7A20, I2C 0x18: SDO->GND, CS->3V3) -----
    dict(ref="U3", value="SC7A20", fp="Package_LGA:LGA-12_2x2mm_P0.5mm", x=43.0, y=36.0, rot=0,
         role="COMMON", lcsc="C2655050",
         pads={"1": "GND", "2": "I2C_SDA", "3": "+3V3", "4": "", "5": "", "6": "", "7": "+3V3",
               "8": "GND", "9": "GND", "10": "+3V3", "11": "", "12": "I2C_SCL"}),
    dict(ref="C7", value="100nF", fp="Capacitor_SMD:C_0603_1608Metric", x=46.5, y=33.0, rot=0,
         role="COMMON", lcsc="C14663", pads={"1": "+3V3", "2": "GND"}),
    dict(ref="R10", value="4.7k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=23.1, rot=0,
         role="COMMON", lcsc="C23162", pads={"1": "+3V3", "2": "I2C_SDA"}),
    dict(ref="R11", value="4.7k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=25.5, rot=0,
         role="COMMON", lcsc="C23162", pads={"1": "+3V3", "2": "I2C_SCL"}),

    # ----- Status LED (active low on strapping GPIO8) -----
    dict(ref="D2", value="LED 3mm", fp="LED_THT:LED_D3.0mm", x=22.0, y=31.0, rot=0,
         role="COMMON", lcsc="", pads={"1": "STATUS_LED", "2": "LED_A"}),
    dict(ref="R12", value="1k", fp="Resistor_SMD:R_0603_1608Metric", x=28.5, y=32.7, rot=0,
         role="COMMON", lcsc="C21190", pads={"1": "+3V3", "2": "LED_A"}),

    # ----- I2C module headers (OLED order GND VCC SCL SDA; AHT20 order VIN GND SCL SDA) -----
    dict(ref="J5", value="OLED SSD1306", fp="Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
         x=33.0, y=44.0, rot=90, role="HOME", lcsc="",
         pads={"1": "GND", "2": "+3V3", "3": "I2C_SCL", "4": "I2C_SDA"}),
    dict(ref="J6", value="AHT20", fp="Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
         x=33.0, y=48.5, rot=90, role="HOME", lcsc="",
         pads={"1": "+3V3", "2": "GND", "3": "I2C_SCL", "4": "I2C_SDA"}),

    # ----- Home: buzzer + SOS -----
    dict(ref="BZ1", value="Buzzer", fp="Buzzer_Beeper:Buzzer_12x9.5RM7.6", x=84.0, y=44.0, rot=0,
         role="HOME", lcsc="", pads={"1": "+3V3", "2": "BUZ_C"}),
    # PN2222A TO-92: 1=E 2=B 3=C (check your 2N2222's pinout before soldering)
    dict(ref="Q1", value="2N2222", fp="Package_TO_SOT_THT:TO-92_Inline", x=76.5, y=46.0, rot=0,
         role="HOME", lcsc="", pads={"1": "GND", "2": "BUZ_B", "3": "BUZ_C"}),
    dict(ref="R13", value="1k", fp="Resistor_SMD:R_0603_1608Metric", x=74.0, y=40.0, rot=0,
         role="HOME", lcsc="C21190", pads={"1": "IO3_BUZ_TRIG", "2": "BUZ_B"}),
    dict(ref="R14", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=74.0, y=42.0, rot=0,
         role="HOME", lcsc="C25804", pads={"1": "BUZ_B", "2": "GND"}),
    # D_SOD-123 pad 1 = cathode
    dict(ref="D3", value="1N4148W", fp="Diode_SMD:D_SOD-123", x=79.0, y=40.0, rot=90,
         role="HOME", lcsc="C81598", pads={"1": "+3V3", "2": "BUZ_C"}),
    dict(ref="SW3", value="SOS", fp="Button_Switch_THT:SW_PUSH_6mm", x=48.0, y=50.0, rot=0,
         role="HOME", lcsc="", pads={"1": "IO4_SOS_ECHO", "2": "GND"}),

    # ----- LoRa (Ra-02; KiCad's Ra-01 footprint has the identical 16-pad 17x16 mm layout) -----
    dict(ref="U5", value="Ai-Thinker Ra-02 433MHz", fp="RF_Module:Ai-Thinker-Ra-01-LoRa",
         x=78.0, y=19.0, rot=0, role="LORA", lcsc="",
         pads={"1": "GND", "2": "GND", "3": "+3V3", "4": "LORA_RST", "5": "", "6": "", "7": "",
               "8": "", "9": "GND", "10": "", "11": "", "12": "LORA_SCK", "13": "LORA_MISO",
               "14": "LORA_MOSI", "15": "LORA_CS", "16": "GND"}),
    dict(ref="C8", value="100uF", fp="Capacitor_SMD:CP_Elec_6.3x5.4", x=78.0, y=32.5, rot=0,
         role="LORA", lcsc="C2887270", pads={"1": "+3V3", "2": "GND"}),

    # ----- Optional GPS (ATGM336H 5-pin breakout, GPS + BeiDou, 3.3 V, 9600 baud NMEA) -----
    # GPIO1 is shared with the soil sensor: JP1 bridge 1-2 = soil (Env), bridge 2-3 = GPS TXD.
    # Power: Q2 (AO3401A P-MOSFET) switches GPS_VCC from +3V3 when STATUS_LED (GPIO8) is LOW, so the
    # LED lights while the GPS is powered. R17 + C11 slow the gate (~5 ms) to limit inrush.
    # Socket order VCC GND TXD RXD PPS: check your breakout's silkscreen; RXD and PPS are not used.
    dict(ref="J9", value="ATGM336H GPS", fp="Connector_PinSocket_2.54mm:PinSocket_1x05_P2.54mm_Vertical",
         x=59.5, y=3.6, rot=90, role="GPS", lcsc="",
         pads={"1": "GPS_VCC", "2": "GND", "3": "GPS_TX", "4": "", "5": ""}),
    dict(ref="JP1", value="SOIL|GPS", fp="Jumper:SolderJumper-3_P1.3mm_Open_Pad1.0x1.5mm_NumberLabels",
         x=66.0, y=11.5, rot=0, role="COMMON", lcsc="",
         pads={"1": "SOIL_SENSOR", "2": "SOIL_ADC", "3": "GPS_TX"}),
    # SOT-23: 1 = G, 2 = S, 3 = D
    dict(ref="Q2", value="AO3401A", fp="Package_TO_SOT_SMD:SOT-23", x=60.5, y=8.0, rot=0,
         role="COMMON", lcsc="C15127", pads={"1": "GPS_EN", "2": "+3V3", "3": "GPS_VCC"}),
    dict(ref="R17", value="47k", fp="Resistor_SMD:R_0603_1608Metric", x=64.0, y=8.5, rot=0,
         role="COMMON", lcsc="C25819", pads={"1": "STATUS_LED", "2": "GPS_EN"}),
    dict(ref="C11", value="100nF", fp="Capacitor_SMD:C_0603_1608Metric", x=61.5, y=11.5, rot=0,
         role="COMMON", lcsc="C14663", pads={"1": "+3V3", "2": "GPS_EN"}),
    dict(ref="C10", value="10uF", fp="Capacitor_SMD:C_0603_1608Metric", x=67.0, y=7.0, rot=90,
         role="COMMON", lcsc="C19702", pads={"1": "GPS_VCC", "2": "GND"}),

    # ----- Env: JSN-SR04T (5 V) + soil -----
    dict(ref="J7", value="JSN-SR04T", fp="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
         x=98.0, y=32.0, rot=0, role="ENV", lcsc="",
         pads={"1": "+5V_ENV", "2": "IO3_BUZ_TRIG", "3": "ECHO_5V", "4": "GND"}),
    dict(ref="J8", value="Soil v1.2", fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
         x=98.0, y=46.0, rot=0, role="ENV", lcsc="",
         pads={"1": "SOIL_SENSOR", "2": "+3V3", "3": "GND"}),
    dict(ref="R15", value="10k", fp="Resistor_SMD:R_0603_1608Metric", x=93.0, y=53.0, rot=0,
         role="ENV", lcsc="C25804", pads={"1": "ECHO_5V", "2": "IO4_SOS_ECHO"}),
    dict(ref="R16", value="20k", fp="Resistor_SMD:R_0603_1608Metric", x=93.0, y=55.0, rot=0,
         role="ENV", lcsc="C4184", pads={"1": "IO4_SOS_ECHO", "2": "GND"}),

    # ----- Battery power path: 12 V in -> TP5100 (2S) -> pack -> switch -> Mini560 -----
    # BarrelJack_Horizontal: 1 = centre (+), 2 = sleeve, 3 = switch
    dict(ref="J2", value="DC 12V", fp="Connector_BarrelJack:BarrelJack_Horizontal", x=14.0, y=40.0, rot=0,
         role="BATT", lcsc="", pads={"1": "+12V_RAW", "2": "GND", "3": "GND"}),
    dict(ref="J3", value="12V / solar", fp="TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
         x=8.5, y=53.0, rot=270, role="BATT", lcsc="", pads={"1": "+12V_RAW", "2": "GND"}),  # inset 4 mm: wire-entry clearance from board edge
    dict(ref="D4", value="SS34", fp="Diode_SMD:D_SMA", x=21.5, y=46.0, rot=0,
         role="BATT", lcsc="C8678", pads={"1": "+12V", "2": "+12V_RAW"}),
    dict(ref="C9", value="220uF 25V", fp="Capacitor_SMD:CP_Elec_6.3x5.4", x=21.5, y=40.5, rot=0,
         role="BATT", lcsc="", pads={"1": "+12V", "2": "GND"}),
    dict(ref="MOD1", side="B", value="TP5100 (2S)", fp="VERS:TP5100_Module", x=32.0, y=61.0, rot=0,
         role="BATT", lcsc="", pads={"1": "+12V", "2": "GND", "3": "GND", "4": "VBAT"}),
    dict(ref="J4", side="B", value="2S 18650",  # back side: battery lead comes straight up from the holder below
         fp="Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
         x=59.0, y=52.0, rot=0, role="BATT", lcsc="", pads={"1": "VBAT", "2": "GND"}),
    dict(ref="SW4", value="POWER", fp="Button_Switch_THT:SW_Slide_SPDT_Straight_CK_OS102011MS2Q",
         x=68.0, y=52.0, rot=0, role="BATT", lcsc="", pads={"1": "", "2": "VBAT", "3": "VSYS"}),
    dict(ref="MOD2", side="B", value="Mini560 3.3V", fp="VERS:Mini560_Module", x=56.0, y=40.0, rot=0,
         role="BATT", lcsc="", pads={"1": "VSYS", "2": "GND", "3": "GND", "4": "+3V3"}),
    dict(ref="MOD3", side="B", value="Mini560 5V", fp="VERS:Mini560_Module", x=81.0, y=62.5, rot=0,
         role="ENV", lcsc="", pads={"1": "VSYS", "2": "GND", "3": "GND", "4": "+5V_ENV"}),
]


def all_nets():
    nets = set()
    for p in PARTS:
        nets.update(n for n in p["pads"].values() if n)
    return sorted(nets)


def net_class(net):
    return "Power" if net in POWER_NETS else "Signal"
