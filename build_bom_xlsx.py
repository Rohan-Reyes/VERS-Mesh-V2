import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

OUT_PATH = r"C:\Users\User\RootFolder\[02] - RESEARCH AND COMPETITIONS\Code\VERS_Mesh_V2\VERS_V2_BOM_Cost_Comparison.xlsx"

FX_PHP_PER_USD = 58.0

# Rows: (Category, Item, Spec/LCSC, Qty_5Node, Shopee_Low_PHP, Shopee_High_PHP, PCBA_USD_or_None_if_same_as_Shopee, Note)
ITEMS = [
    # Common Base (x5)
    ("Common Base", "MCU Module (ESP32-S3-MINI-1-N8 / C3 SuperMini)", "LCSC C2913206 (Ext)", 5, 135, 320, 4.76, "Shopee: C3 SuperMini ~P135 / S3 DevKit ~P320; LCSC: S3-MINI-1-N8 $4.76 (1+)"),
    ("Common Base", "Seismic / Tilt IMU (LSM6DS3TR-C)", "LCSC C967633 (Ext)", 5, 120, 250, 1.33, "Replaces EOL MPU6050; LCSC $1.33 (1+)"),
    ("Common Base", "Power Monitor (INA219AIDCNR)", "LCSC INA219 (Ext)", 5, 80, 160, 1.37, "12-bit I2C shunt monitor; LCSC $1.37 (1+)"),
    ("Common Base", "USB-C + SS34 + 3.3V LDO + Passives + LED + Btn", "Basic LCSC parts", 5, 45, 80, 0.70, "JLCPCB Basic parts ($0 loading fee)"),

    # Home Node Add-Ons (x2)
    ("Home (x2)", "Temp & Humidity (SHT40-AD1B-R2)", "LCSC SHT40 (Ext)", 2, 150, 350, 1.10, "Shopee breakout P150-350; LCSC DFN-4 ~$1.10"),
    ("Home (x2)", "VOC / Gas Sensor (SGP40 / ENS160)", "LCSC SGP40-D-R4", 2, 250, 500, 4.50, "Shopee breakout P250-500; LCSC DFN-6 ~$4.50+"),
    ("Home (x2)", "0.96\" I2C OLED (SSD1306)", "Plug-in module", 2, 60, 130, None, "Always plug-in header (same price)"),
    ("Home (x2)", "Buzzer + 2N2222 + 1k Resistor", "THT/SMD", 2, 15, 30, 0.20, "Local alert siren"),
    ("Home (x2)", "TP5100 2S Charger Module", "Plug-in daughterboard", 2, 30, 75, None, "Shopee P30-75 (set to 2S 8.4V)"),
    ("Home (x2)", "Mini560 3.3V Buck Module", "Plug-in daughterboard", 2, 40, 90, None, "Shopee P40-90"),
    ("Home (x2)", "2S 18650 Pack + BMS + 12V Adapter", "Local battery/PSU", 2, 350, 480, None, "2x 18650 + 2S BMS + 12V 2A adapter"),

    # Environmental Node Add-Ons (x1)
    ("Env Node (x1)", "Ai-Thinker Ra-02 SX1278 433MHz + Antenna", "Plug-in / Castellated", 1, 120, 250, None, "Shopee P120-250 w/ antenna"),
    ("Env Node (x1)", "A02YYUW Waterproof UART Ultrasonic", "Cable probe", 1, 350, 650, None, "Shopee P350-650 (3cm blind zone)"),
    ("Env Node (x1)", "Capacitive Soil v1.2 + ADS1115 ADC", "Probe + I2C ADC", 1, 110, 200, None, "Coat edges w/ silicone/epoxy"),
    ("Env Node (x1)", "TP5100 2S Charger Module", "Plug-in daughterboard", 1, 30, 75, None, "Solar MPPT-friendly 5-18V input"),
    ("Env Node (x1)", "Mini560 Buck (1x 3.3V + 1x 5V)", "2x modules", 2, 40, 90, None, "3.3V for MCU/LoRa, 5V for A02YYUW"),
    ("Env Node (x1)", "2S 18650 Pack + 12V 5W Solar Panel", "Outdoor power", 1, 550, 850, None, "Solar + 2S Li-ion"),

    # LoRa Extender Node Add-Ons (x1)
    ("Extender (x1)", "Ai-Thinker Ra-02 SX1278 433MHz + Antenna", "Plug-in / Castellated", 1, 120, 250, None, "Shopee P120-250"),
    ("Extender (x1)", "TP5100 2S Charger Module", "Plug-in daughterboard", 1, 30, 75, None, "2S 8.4V"),
    ("Extender (x1)", "Mini560 3.3V Buck Module", "Plug-in daughterboard", 1, 40, 90, None, "3.3V rail"),
    ("Extender (x1)", "2S 18650 Pack + 12V Adapter", "Backup power", 1, 350, 480, None, "Always-on relay"),

    # Pi Receiver Node Add-Ons (x1)
    ("Receiver (x1)", "Ai-Thinker Ra-02 SX1278 433MHz + Antenna", "Plug-in / Castellated", 1, 120, 250, None, "Powered via Raspberry Pi USB-C"),
    ("Receiver (x1)", "USB-C Data Cable (to Raspberry Pi)", "Cable", 1, 60, 120, None, "Serial JSON bridge to Mosquitto"),

    # Enclosures & MISC
    ("Cases & MISC", "3D Printed Cases (5x PETG, DIY ~600g)", "1kg PETG spool", 1, 650, 850, None, "Outsourced print ~P3,000-4,500"),
    ("Cases & MISC", "Waterproof Glands, Brass Inserts, Screws, Wires", "Hardware pack", 1, 900, 1400, None, "PG7/PG9 glands, M3 inserts, JST, caps"),
]


def build_workbook():
    wb = openpyxl.Workbook()

    # Styles
    hdr_fill = PatternFill("solid", fgColor="1F4E78")
    hdr_font = Font(bold=True, color="FFFFFF", size=11)
    sub_fill = PatternFill("solid", fgColor="D9E1F2")
    tot_fill = PatternFill("solid", fgColor="E2EFDA")
    bold_font = Font(bold=True, size=11)
    thin = Side(border_style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ---------------- Sheet 1: Per_Item_Comparison ----------------
    ws1 = wb.active
    ws1.title = "Per_Item_Comparison"

    ws1["A1"] = "VERS Mesh V2 — Per-Item Cost Comparison (Shopee PH Hand-Solder vs. JLCPCB PCBA)"
    ws1["A1"].font = Font(bold=True, size=13, color="1F4E78")
    ws1["A2"] = "FX Rate (PHP / USD):"
    ws1["B2"] = FX_PHP_PER_USD
    ws1["B2"].number_format = "#,##0.00"
    ws1["C2"] = "Note: PCBA column uses LCSC 1+ pricing where SMD-assembled, or Shopee mid-price for plug-in modules."

    headers = [
        "Category", "Item / Module", "Spec / LCSC", "Qty (5-Node)",
        "Shopee Low (₱)", "Shopee High (₱)", "Shopee Mid (₱)",
        "LCSC / PCBA (USD)", "PCBA Unit (₱)",
        "Hand-Solder Total (₱)", "PCBA Total (₱)", "Notes"
    ]
    row_idx = 4
    for col, h in enumerate(headers, 1):
        c = ws1.cell(row=row_idx, column=col, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws1.row_dimensions[row_idx].height = 28

    start_data = 5
    for i, item in enumerate(ITEMS):
        r = start_data + i
        cat, name, spec, qty, s_low, s_high, pcba_usd, note = item
        ws1.cell(r, 1, cat)
        ws1.cell(r, 2, name)
        ws1.cell(r, 3, spec)
        ws1.cell(r, 4, qty)
        ws1.cell(r, 5, s_low).number_format = "₱#,##0.00"
        ws1.cell(r, 6, s_high).number_format = "₱#,##0.00"
        ws1.cell(r, 7, f"=AVERAGE(E{r},F{r})").number_format = "₱#,##0.00"
        if pcba_usd is not None:
            ws1.cell(r, 8, pcba_usd).number_format = "$#,##0.00"
            ws1.cell(r, 9, f"=H{r}*$B$2").number_format = "₱#,##0.00"
        else:
            ws1.cell(r, 8, "-")
            ws1.cell(r, 9, f"=G{r}").number_format = "₱#,##0.00"
        ws1.cell(r, 10, f"=D{r}*G{r}").number_format = "₱#,##0.00"
        ws1.cell(r, 11, f"=D{r}*I{r}").number_format = "₱#,##0.00"
        ws1.cell(r, 12, note)

        for col in range(1, 13):
            ws1.cell(r, col).border = border
            if col in (4, 5, 6, 7, 8, 9, 10, 11):
                ws1.cell(r, col).alignment = Alignment(horizontal="right", vertical="center")

    end_data = start_data + len(ITEMS) - 1
    tot_r = end_data + 1
    ws1.cell(tot_r, 1, "SUBTOTAL (PARTS ONLY)").font = bold_font
    ws1.cell(tot_r, 10, f"=SUM(J{start_data}:J{end_data})").number_format = "₱#,##0.00"
    ws1.cell(tot_r, 11, f"=SUM(K{start_data}:K{end_data})").number_format = "₱#,##0.00"
    for col in range(1, 13):
        ws1.cell(tot_r, col).fill = sub_fill
        ws1.cell(tot_r, col).font = bold_font
        ws1.cell(tot_r, col).border = border

    # Fixed Fabrication & Assembly Fees rows
    fees = [
        ("Bare Unified PCB (5 pcs) + PH Shipping", 2.00, 18.00),
        ("JLCPCB Economic PCBA Setup ($8) + Stencil ($1.50) + 3 Ext ($9) + PCB ($2) + Courier ($20)", None, 40.50),
    ]
    f1 = tot_r + 1
    ws1.cell(f1, 1, "FAB / ASSEMBLY FEES")
    ws1.cell(f1, 2, "Bare PCB (5 pcs) + Economy/Courier Shipping (Hand-Solder option)")
    ws1.cell(f1, 8, 20.00).number_format = "$#,##0.00"
    ws1.cell(f1, 10, f"=H{f1}*$B$2").number_format = "₱#,##0.00"
    ws1.cell(f1, 11, 0).number_format = "₱#,##0.00"
    ws1.cell(f1, 12, "$2 PCB + ~$18 shipping")

    f2 = tot_r + 2
    ws1.cell(f2, 1, "FAB / ASSEMBLY FEES")
    ws1.cell(f2, 2, "JLCPCB Economic PCBA Fixed Fees + Courier Shipping (PCBA option)")
    ws1.cell(f2, 8, 40.50).number_format = "$#,##0.00"
    ws1.cell(f2, 10, 0).number_format = "₱#,##0.00"
    ws1.cell(f2, 11, f"=H{f2}*$B$2").number_format = "₱#,##0.00"
    ws1.cell(f2, 12, "$2 PCB + $8 Econ Setup + $1.50 Stencil + $9 (3x$3 Ext) + $20 Courier")

    for r in (f1, f2):
        for col in range(1, 13):
            ws1.cell(r, col).border = border

    grand_r = f2 + 1
    ws1.cell(grand_r, 1, "GRAND TOTAL (5-NODE PROJECT)").font = bold_font
    ws1.cell(grand_r, 10, f"=J{tot_r}+J{f1}").number_format = "₱#,##0.00"
    ws1.cell(grand_r, 11, f"=K{tot_r}+K{f2}").number_format = "₱#,##0.00"
    ws1.cell(grand_r, 12, "Includes 5 active nodes, 3D PETG cases, & MISC")
    for col in range(1, 13):
        ws1.cell(grand_r, col).fill = tot_fill
        ws1.cell(grand_r, col).font = bold_font
        ws1.cell(grand_r, col).border = border

    widths1 = [16, 44, 22, 12, 15, 15, 15, 16, 15, 18, 16, 48]
    for idx, w in enumerate(widths1, 1):
        ws1.column_dimensions[get_column_letter(idx)].width = w

    # ---------------- Sheet 2: Scaling_50_Nodes ----------------
    ws2 = wb.create_sheet("Scaling_50_Nodes")
    ws2["A1"] = "Home Node Unit Cost Scaling (5 vs 10 vs 50 Nodes)"
    ws2["A1"].font = Font(bold=True, size=13, color="1F4E78")

    s_headers = ["Batch Size (Nodes)", "JLCPCB Fixed + Ship (₱)", "Fixed Share / Node (₱)", "PCBA Core + Home Add-Ons / Node (₱)", "Total PCBA / Home Node (₱)", "Hand-Solder / Home Node (₱)"]
    for col, h in enumerate(s_headers, 1):
        c = ws2.cell(3, col, h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.border = border
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    ws2.row_dimensions[3].height = 28

    for idx, qty in enumerate([5, 10, 50], start=4):
        ws2.cell(idx, 1, qty)
        ws2.cell(idx, 2, f"=Per_Item_Comparison!$K${f2}").number_format = "₱#,##0.00"
        ws2.cell(idx, 3, f"=B{idx}/A{idx}").number_format = "₱#,##0.00"
        # Core PCBA per node + Home add-ons per node
        ws2.cell(idx, 4, "=(SUM(Per_Item_Comparison!K5:K8)/5)+(SUM(Per_Item_Comparison!K9:K15)/2)").number_format = "₱#,##0.00"
        ws2.cell(idx, 5, f"=C{idx}+D{idx}").number_format = "₱#,##0.00"
        ws2.cell(idx, 6, "=(SUM(Per_Item_Comparison!J5:J8)/5)+(SUM(Per_Item_Comparison!J9:J15)/2)+(Per_Item_Comparison!J31/5)").number_format = "₱#,##0.00"
        for col in range(1, 7):
            ws2.cell(idx, col).border = border

    for idx, w in enumerate([18, 22, 22, 32, 24, 26], 1):
        ws2.column_dimensions[get_column_letter(idx)].width = w

    wb.save(OUT_PATH)
    print(f"Saved: {OUT_PATH}")


if __name__ == "__main__":
    build_workbook()
