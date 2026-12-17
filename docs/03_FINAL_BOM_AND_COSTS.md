# 03 — Final NSTF 5-Node BOM & Cost Breakdown

> **Rev 2.1 note (2026-12-17):** the board changed after these prices were estimated: ESP32-C3-WROOM-02-N4
> instead of the MINI-1, 100 × 70 mm instead of 85 × 60 mm (still inside JLC's $2 ≤100 × 100 mm tier), and the
> common base now also carries the parts the old board was missing (USB-C CC resistors, EN reset RC, RESET/BOOT
> buttons, strap pull-ups, status LED). The totals below are the **pre-rev-2.1 estimate** — re-quote the common
> base on JLCPCB with [`hardware/kicad_v2/jlcpcb_bom_common.csv`](../hardware/kicad_v2/jlcpcb_bom_common.csv)
> and `jlcpcb_cpl_common.csv` before quoting a final figure. The demo still needs **no gas sensor** (firmware
> reports `gas: 0`), no INA219 and no ADS1115: battery voltage is read through the on-board divider.

All prices are in **Philippine Pesos (₱)** at ₱58 = $1 USD, **excluding shipping**, **excluding 3D case costs**, and with **solar panel omitted** (footprint left on PCB for future use).

---

## 1. Final Out-of-Pocket Summary (5-Node NSTF Demo)

| Node Role | Qty | Common Base *(5-pc PCBA)* | Add-Ons Needed | Unit Cost (₱) | Subtotal (₱) |
| :--- | :---: | :---: | :--- | :---: | :---: |
| **Home Node** | 2 | ₱423.80 | `AHT20` (₱35) | ₱458.80 | **₱917.60** |
| **Environmental Node** | 1 | ₱423.80 | `Ra-02` + ant (₱185) + `JSN-SR04T` (₱115) | ₱723.80 | **₱723.80** |
| **LoRa Extender Node** | 1 | ₱423.80 | `Ra-02` + ant (₱185) | ₱608.80 | **₱608.80** |
| **Pi Receiver Node** | 1 | ₱423.80 | `Ra-02` + ant (₱185) | ₱608.80 | **₱608.80** |
| **GRAND TOTAL** | **5** | **₱2,119.00** | **₱740.00** | — | **₱2,859.00** |

---

## 2. Budget `ESP32-C3` Common Base Breakdown (No Shipping)

| Component | 5-pc PCBA / Board | 50-pc PCBA / Board |
| :--- | :---: | :---: |
| `ESP32-C3-WROOM-02-N4` (LCSC C2934560; was MINI-1 at this estimate) | ~₱115.00 | ~₱105.00 |
| `SC7A20` 3-axis accelerometer (LCSC C2655050) | ~₱45.00 | ~₱35.00 |
| 2-Resistor `Vbat` Divider | ~₱1.00 | ~₱1.00 |
| USB-C + `SS34` + `3.3 V` LDO + Passives | ~₱25.00 | ~₱22.00 |
| **Components Subtotal** | **~₱186.00** | **~₱163.00** |
| JLCPCB PCB Fab ($2) + Econ Setup ($8) + Stencil ($1.50) + Ext Fees ($9) = **$20.50 (₱1,189)** | ₱237.80 *(÷ 5)* | ₱23.78 *(÷ 50)* |
| **Total Common Base (No Shipping)** | **~₱423.80** | **~₱186.78** |

---

## 3. Complete Master Partlist (Every Component Used)

### A. To-Buy / PCBA Items (₱2,859.00 Total)
- `5×` Unified `ESP32-C3` Common Base boards (JLCPCB PCBA) — **₱2,119.00**
- `2×` `AHT20` Temp & Humidity sensors *(Home Nodes)* — **₱70.00**
- `3×` `Ai-Thinker Ra-02` SX1278 433 MHz LoRa + Antenna *(Env, Extender, Receiver)* — **₱555.00**
- `1×` `JSN-SR04T` Waterproof Ultrasonic *(Env Node)* — **₱115.00**

### B. Already Owned Items (₱0)
- `4×` `TP5100` (2S 8.4 V mode) + `4×` `2S 18650` packs & holders + `4×` 12 V power sources
- `5×` `Mini560` buck converters (`4× 3.3 V`, `1× 5 V`)
- `2×` `SSD1306` 0.96" I2C OLED displays
- `2×` Buzzers + `2×` `2N2222` NPN transistors
- `5×` Tactile Push Buttons + `5×` Status LEDs
- `1×` Capacitive Soil Moisture v1.2 sensor
- `1×` USB-C Data Cable *(Pi Receiver → Raspberry Pi)*

---

## 4. 50-Node Barangay Scaling (Home Node)
At 50 pcs JLCPCB PCBA (no shipping, no case, using owned power/UI parts or bulk equivalents), each Home Node Common Base drops to **~₱186.78**, bringing a full Home Node well under the **₱500** goal.

See [VERS_V2_BOM_Cost_Comparison.xlsx](../VERS_V2_BOM_Cost_Comparison.xlsx) for the interactive full-spec vs. hand-solder spreadsheet.
