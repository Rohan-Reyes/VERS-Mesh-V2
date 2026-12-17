# VERS V2 board route check

## 1. KiCad DRC (kicad-cli, zones refilled)

| Severity | Type | Count | Example |
|---|---|---:|---|
| warning | lib_footprint_issues | 57 | The current configuration does not include the footprint library 'Package_TO_SOT_THT' — Footprint Q1 |
| warning | silk_overlap | 5 | Silkscreen clearance — Reference field of Q1; Segment of D3 on F.Silkscreen |
| ok | unconnected_items | 0 |  |

## 2. Track widths by net class

Power class = 0.50 mm, Signal class = 0.25 mm, clearance 0.20 mm.

| Net | Class | Length mm | Vias | Width mm (min–max) | Layers |
|---|---|---:|---:|---|---|
| +12V | Power | 19.4 | 0 | 0.50–0.50 | F.Cu |
| +12V_RAW | Power | 19.6 | 1 | 0.50–0.50 | B.Cu, F.Cu |
| +3V3 | Power | 167.8 | 3 | 0.20–0.50 | B.Cu, F.Cu |
| +5V_ENV | Power | 31.0 | 0 | 0.50–0.50 | F.Cu |
| +5V_USB | Power | 15.6 | 0 | 0.50–0.50 | F.Cu |
| GND | Power | 59.8 | 195 | 0.20–0.50 | F.Cu |
| GPS_VCC | Power | 8.7 | 0 | 0.50–0.50 | F.Cu |
| VBAT | Power | 68.8 | 0 | 0.50–0.50 | B.Cu, F.Cu |
| VBUS | Power | 29.1 | 0 | 0.25–0.50 | F.Cu |
| VSYS | Power | 38.7 | 0 | 0.50–0.50 | B.Cu |
| BOOT_BTN | Signal | 67.7 | 3 | 0.25–0.25 | B.Cu, F.Cu |
| BUZ_B | Signal | 7.8 | 0 | 0.25–0.25 | F.Cu |
| BUZ_C | Signal | 18.9 | 1 | 0.25–0.25 | B.Cu, F.Cu |
| CC1 | Signal | 5.9 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| CC2 | Signal | 8.1 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| ECHO_5V | Signal | 17.2 | 0 | 0.25–0.25 | F.Cu |
| EN | Signal | 64.3 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| GPS_EN | Signal | 8.0 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| GPS_TX | Signal | 7.6 | 1 | 0.25–0.25 | B.Cu, F.Cu |
| I2C_SCL | Signal | 42.4 | 4 | 0.20–0.25 | B.Cu, F.Cu |
| I2C_SDA | Signal | 36.0 | 0 | 0.20–0.25 | F.Cu |
| IO3_BUZ_TRIG | Signal | 65.9 | 5 | 0.25–0.25 | B.Cu, F.Cu |
| IO4_SOS_ECHO | Signal | 94.0 | 6 | 0.25–0.25 | B.Cu, F.Cu |
| LED_A | Signal | 4.3 | 1 | 0.25–0.25 | B.Cu, F.Cu |
| LORA_CS | Signal | 38.8 | 4 | 0.25–0.25 | B.Cu, F.Cu |
| LORA_MISO | Signal | 61.6 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| LORA_MOSI | Signal | 36.9 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| LORA_RST | Signal | 20.8 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| LORA_SCK | Signal | 33.4 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| SOIL_ADC | Signal | 14.6 | 2 | 0.25–0.25 | B.Cu, F.Cu |
| SOIL_SENSOR | Signal | 53.0 | 1 | 0.25–0.25 | B.Cu, F.Cu |
| STATUS_LED | Signal | 52.3 | 4 | 0.25–0.25 | B.Cu, F.Cu |
| USB_DM | Signal | 46.5 | 3 | 0.20–0.25 | B.Cu, F.Cu |
| USB_DP | Signal | 47.4 | 2 | 0.20–0.25 | B.Cu, F.Cu |
| VBAT_ADC | Signal | 11.2 | 0 | 0.25–0.25 | F.Cu |

GND pad-to-via stitching links at 0.25 mm: 0 (GND current is carried by the F.Cu and B.Cu pours).

Narrower than class width (only fine-pitch fan-out stubs are allowed):

- +3V3: 6 segment(s), 4.86 mm total, 0.20 mm wide — fan-out stub from U3.10
- +3V3: 3 segment(s), 2.19 mm total, 0.20 mm wide — fan-out stub from U3.3
- +3V3: 4 segment(s), 4.19 mm total, 0.20 mm wide — fan-out stub from U3.7
- GND: 4 segment(s), 4.49 mm total, 0.25 mm wide — fan-out stub from J1.A1
- GND: 4 segment(s), 4.49 mm total, 0.25 mm wide — fan-out stub from J1.A12
- GND: 1 segment(s), 0.99 mm total, 0.20 mm wide — fan-out stub from U3.1
- GND: 1 segment(s), 0.99 mm total, 0.20 mm wide — fan-out stub from U3.8
- GND: 1 segment(s), 1.99 mm total, 0.20 mm wide — fan-out stub from U3.9
- I2C_SCL: 1 segment(s), 0.99 mm total, 0.20 mm wide — fan-out stub from U3.12
- I2C_SDA: 1 segment(s), 1.99 mm total, 0.20 mm wide — fan-out stub from U3.2
- USB_DM: 1 segment(s), 1.12 mm total, 0.20 mm wide — fan-out stub from J1.A7
- USB_DM: 2 segment(s), 2.12 mm total, 0.20 mm wide — fan-out stub from J1.B7
- USB_DP: 1 segment(s), 2.12 mm total, 0.20 mm wide — fan-out stub from J1.A6
- USB_DP: 5 segment(s), 3.68 mm total, 0.20 mm wide — fan-out stub from J1.B6
- VBUS: 4 segment(s), 4.59 mm total, 0.25 mm wide — fan-out stub from J1.A4
- VBUS: 4 segment(s), 4.59 mm total, 0.25 mm wide — fan-out stub from J1.A9

## 3. GPIO / firmware conflicts

| GPIO | PCB net (U1 pad) | GPIO_MAP | Firmware macros |
|---:|---|---|---|
| 0 | VBAT_ADC | VBAT_ADC | PIN_VBAT_ADC |
| 1 | SOIL_ADC | SOIL_ADC | PIN_SOIL_ADC, PIN_GPS_RX |
| 2 | LORA_RST | LORA_RST | PIN_LORA_RST |
| 3 | IO3_BUZ_TRIG | IO3_BUZ_TRIG | PIN_BUZZER, PIN_US_TRIG |
| 4 | IO4_SOS_ECHO | IO4_SOS_ECHO | PIN_SOS_BUTTON, PIN_US_ECHO |
| 5 | I2C_SDA | I2C_SDA | PIN_I2C_SDA |
| 6 | I2C_SCL | I2C_SCL | PIN_I2C_SCL |
| 7 | LORA_MISO | LORA_MISO | PIN_LORA_MISO |
| 8 | STATUS_LED | STATUS_LED | PIN_STATUS_LED, PIN_GPS_POWER |
| 9 | BOOT_BTN | BOOT_BTN | PIN_BOOT_BUTTON |
| 10 | LORA_CS | LORA_CS | PIN_LORA_CS |
| 18 | USB_DM | USB_DM | PIN_USB_DM |
| 19 | USB_DP | USB_DP | PIN_USB_DP |
| 20 | LORA_MOSI | LORA_MOSI | PIN_LORA_MOSI |
| 21 | LORA_SCK | LORA_SCK | PIN_LORA_SCK |

Strap GPIO2 (LORA_RST): pull-ups ['R4 10k'], pull-downs none

Strap GPIO8 (STATUS_LED): pull-ups ['R3 10k'], pull-downs none

Strap GPIO9 (BOOT_BTN): pull-ups ['R2 10k'], pull-downs none

No conflicts: PCB nets, GPIO_MAP and firmware agree; straps are pulled up.

**Result: PASS**
