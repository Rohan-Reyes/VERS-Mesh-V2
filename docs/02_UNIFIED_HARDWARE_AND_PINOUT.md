# 02 — Unified Hardware, Power Tree & Pinout (rev 2.2, `ESP32-C3-WROOM-02`)

**Single source of truth:** [`hardware/vers_board_netlist.py`](../hardware/vers_board_netlist.py) (parts, nets, placement, roles)
and [`common/VersBoardPins.h`](../common/VersBoardPins.h) (firmware pins). `hardware/check_routes.py` fails if the
PCB, the netlist and the firmware disagree.

## 1. Unified carrier PCB
One **100 × 70 mm, 2-layer** board for all four roles. Role parts are simply populated or left off
(KiCad DNP per role, see `NODE_ROLES` in the netlist):

| Role | Populated on top of the common base |
| :--- | :--- |
| Home | OLED + AHT20 sockets, buzzer + 2N2222 driver, SOS button, battery power path |
| Environmental | Ra-02, JSN-SR04T + soil headers, ECHO 5 V→3.3 V divider, Mini560 5 V, battery power path |
| LoRa Extender | Ra-02, battery power path |
| Pi Receiver | Ra-02 only — powered and connected over USB-C from the Raspberry Pi |

**Common base (JLC PCBA):** ESP32-C3-WROOM-02-N4, SC7A20 accelerometer, USB-C (with 5.1 k CC pull-downs),
SS34 + AP2112K-3.3 USB supply, EN reset RC, RESET/BOOT buttons, strap pull-ups, status LED, battery divider.

Why the WROOM-02 instead of the ESP32-C3-MINI-1: KiCad's library has a verified footprint **and** 3D model for
the WROOM-02 (none for the MINI-1), it is the same ESP32-C3 with the same GPIOs, and its castellated pads can
be hand-soldered. Price is within a few pesos.

**Optional GPS (any role, rev 2.2):** socket J9 takes a 5-pin ATGM336H breakout (GPS + BeiDou, 3.3 V,
9600 baud). It is left empty by default; plug a module into whichever node needs a position. See section 3a.

**Connector placement (rev 2.2):** the battery JST **J4 is on the back**, between MOD1 and MOD3, so the lead from
the 2S holder on the enclosure floor plugs in straight from below. The 12 V / solar terminal **J3 sits 3.4 mm in
from the left edge** so the wire can bend into the screw clamp through the wall slot.

The board grew from 85 × 60 to 100 × 70 mm so the hand-soldered power modules (TP5100, Mini560) can sit on
the **back** with no front-side through-hole part above them. JLC's $2 price applies up to 100 × 100 mm.

## 2. Power tree
```text
[12 V DC jack J2] ─┐
                   ├─► SS34 (D4, reverse/solar blocking) ─► +12V ─► TP5100 (2S, 8.4 V) ─► VBAT ─► JST J4 (2S 18650)
[12 V / solar J3] ─┘                                                                      │
                                                                       POWER slide SW4 ◄──┘
                                                                              │ VSYS
                                         ┌────────────────────────────────────┴────────────┐
                                         ▼                                                 ▼
                                  Mini560 3.3 V (MOD2) ─► +3V3              Mini560 5 V (MOD3, Env only) ─► +5V_ENV (JSN-SR04T)
[USB-C VBUS] ─► SS34 (D1) ─► +5V_USB ─► AP2112K-3.3 (U2, EN tied to VIN) ─► +3V3
```
- The TP5100 cannot charge 2S from 5 V USB; it needs the 9–15 V input (12 V adapter now, 12 V 3 W panel later).
- `+3V3` can be fed by the Mini560 (battery) and the AP2112K (USB) at the same time while flashing; both
  regulate to 3.3 V. The Pi Receiver populates no battery parts and runs from USB only.
- Battery sense: R8 100 k / R9 33 k from VBAT to GPIO0 (8.4 V → 2.08 V), C6 100 nF.

Fixes against the rev 2.0 placeholder board: the SS34 no longer ties USB 5 V straight onto +3V3, the AP2112K
output is pin 5 (pin 3 is EN), the ESP32 has an EN RC, USB-C has its CC resistors.

## 3. GPIO map (ESP32-C3-WROOM-02)

| GPIO | Net | Home | Environmental | Extender / Pi Rx |
| ---: | :--- | :--- | :--- | :--- |
| 0 | `VBAT_ADC` | battery divider | battery divider | battery divider (0 V on USB-only Rx) |
| 1 | `SOIL_ADC` | GPS TXD (optional, JP1 2-3) | soil v1.2 (J8, JP1 1-2) **or** GPS | GPS TXD (optional, JP1 2-3) |
| 2 | `LORA_RST` | – | Ra-02 RESET | Ra-02 RESET |
| 3 | `IO3_BUZ_TRIG` | buzzer driver | JSN-SR04T TRIG (J7) | – |
| 4 | `IO4_SOS_ECHO` | SOS button (INPUT_PULLUP) | JSN-SR04T ECHO via 10 k/20 k | – |
| 5 / 6 | `I2C_SDA` / `I2C_SCL` | SC7A20, OLED, AHT20 | SC7A20 | SC7A20 |
| 7 | `LORA_MISO` | – | Ra-02 | Ra-02 |
| 8 | `STATUS_LED` | LED (active low); LOW also powers the GPS | same | same |
| 9 | `BOOT_BTN` | BOOT button | BOOT button | BOOT button |
| 10 | `LORA_CS` | – | Ra-02 NSS | Ra-02 NSS |
| 18 / 19 | `USB_DM` / `USB_DP` | native USB | native USB | native USB (Pi serial link) |
| 20 / 21 | `LORA_MOSI` / `LORA_SCK` | – | Ra-02 | Ra-02 |

**Strapping pins:** GPIO2 (R4) and GPIO8 (R3) have 10 k pull-ups and nothing pulls them low at reset; GPIO9 is
the BOOT button with R2 pull-up. LoRa CS (GPIO10) has a pull-up so the radio stays deselected during boot.
Ra-02 **DIO0 is not wired**: the firmware polls `REG_IRQ_FLAGS` over SPI.

### 3a. Optional GPS (J9, JP1, Q2)
- **J9 pin order: VCC, GND, TXD, RXD, PPS.** Check your breakout's silkscreen, because 5-pin ATGM336H boards
  differ. Only VCC, GND and TXD are used; RXD and PPS are not connected (no spare GPIO).
- **JP1** (3-pad solder jumper, open from the factory) chooses what GPIO1 reads. Bridge **1-2 for the soil
  sensor** (Env) or **2-3 for GPS TXD**. An Env node therefore has soil **or** GPS, not both.
- **Power:** Q2 (AO3401A P-MOSFET) switches `GPS_VCC` from +3V3 while GPIO8 is LOW. R17 47 k + C11 100 nF slow the
  gate to about 5 ms so the module's capacitors do not dip the 3.3 V rail. The status LED is lit whenever the
  GPS is powered. Q2, R17, C10 and C11 are on every board (JLC), so adding GPS is only plug-in + jumper.
- **Firmware** (`common/VersGps.h`, fw 2.3.0): each boot powers the GPS for up to 4 s to see whether it answers.
  With no module, the GPS is switched off and soil keeps working. With a module, the node waits up to 3 min
  for a fix (≥ 4 satellites, HDOP ≤ 5), stores it in NVS, and switches the GPS off. Later boots reuse the stored
  fix. Nodes send `VERS_MSG_NODE_LOCATION` at boot and every 6 h, and the gateway publishes it to
  `vers/location/<tag>`. Nodes without GPS can be built with `-DVERS_NODE_LAT=.. -DVERS_NODE_LON=..`.
- **Height:** the module stands about 16.3 mm above the board, and the enclosure lid now clears 18.4 mm.
  Indoors under a concrete roof a fix may never come. It works best on Env and extender nodes outdoors.

I2C addresses: SC7A20 `0x18` (SDO→GND, CS→3V3), SSD1306 `0x3C`, AHT20 `0x38`. The firmware driver
(`common/VersAccel.h`) also accepts LIS2DH12/LIS3DH and, for breadboard tests, an MPU6050 at `0x68`.

## 4. Routing (2 layers, checked)
- Net classes: **Power 0.50 mm**, **Signal 0.25 mm**, clearance 0.20 mm; GND pours on both layers with stitching vias.
- Fine-pitch fan-out only: SC7A20 (0.5 mm LGA) and the USB-C pads use 0.20–0.25 mm stubs under 5 mm long.
  USB D+/D- cross with two 0.45/0.2 mm vias next to the connector.
- `hardware/kicad_v2/route_check_report.md` has the latest DRC summary, per-net widths/lengths and the
  GPIO/firmware cross-check.

## 5. Before ordering boards
- **Measure your TP5100 and Mini560 modules** and edit `MODULES` in `build_kicad_board.py` (outline and header
  spacing are approximate), then rebuild.
- Check your 2N2222's pinout against Q1 (PN2222A TO-92 order E-B-C).
- Check your ATGM336H breakout's pin order against J9 (VCC GND TXD RXD PPS).
- Check the OLED/AHT20 module pin order against J5 (GND VCC SCL SDA) and J6 (VIN GND SCL SDA).
- Open the board in KiCad 10, run DRC once in the GUI, and review the antenna keep-out area.

## 6. Future production upgrades
- Seismic: SC7A20 → LSM6DS3TR-C or ICM-42688-P. Flood: JSN-SR04T → A02YYUW. Gas/fire: SGP40 or ENS160 + SHT40.
