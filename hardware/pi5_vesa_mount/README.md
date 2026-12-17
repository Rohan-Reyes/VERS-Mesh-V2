# VERS Pi 5 VESA mount — rev B (receiver + backup power)

Built from the original three-part Pi 5 design in `Downloads/` (`VERS_Pi5_1_Base.stl`, `VERS_Pi5_2_Lid.stl`,
`VERS_Pi5_3_WallPlate.stl`, left untouched) by `build_pi5_vesa_mount.py` (Blender 5.2, headless):

```
"C:/Program Files/Blender Foundation/Blender 5.2/blender.exe" -b --python build_pi5_vesa_mount.py -- [--fast] [--stl-only]
```

## Print list (all watertight, mm)
| File | Qty | Size | What changed |
| --- | ---: | --- | --- |
| `VERS_Pi5_1_Base_tall.stl` | 1 | 111.4 × 96.4 × 40 | Original Pi 5 base raised 12 mm above z = 25 (port cut-outs, standoffs, tabs unchanged) so it is level with the bay |
| `VERS_Pi5_4_Receiver_UPS_Bay.stl` | 1 | 108.4 × 96.4 × 40 | **New** side bay: honeycomb floor, corner bosses that take the original lid, 4 × M3 standoffs (25 mm) for the VERS receiver board, UPS standoffs, 18650 holder rails; openings for receiver USB-C, UPS USB-C in/out, SMA bulkhead, side vents |
| `VERS_Pi5_2_Lid_print_x2.stl` | **2** | 108.4 × 96.4 × 8 | Original lid, unchanged (one per bay) |
| `VERS_Pi5_3_VESA_Plate_Double.stl` | 1 | 220 × 119 × 8.3 | Two original plates bridged side by side + **VESA 75 and VESA 100** M4 holes (counterbored on the slot side so heads sit below the sliding lids) |

The double plate is exactly 220 mm wide: fine on a 256 mm bed, edge-to-edge on a 220 mm bed (print it diagonally or
with a 0-mm skirt).

## Layout (looking at the back of the monitor)
- Plate screws to the monitor's VESA holes; both cases slide down onto it on the original dovetail rails.
- **Pi 5 bay:** micro-HDMI + USB-C power face down, USB/Ethernet to the side.
- **Receiver/UPS bay:** 2 × 18650 holder (77 × 41 × 21) and a 5 V UPS board on the floor; the VERS receiver board
  (rev 2.1, receiver role) on standoffs above. The SMA antenna points up; the receiver's USB-C exits the outer side;
  UPS input (5 V adapter) and output (to the Pi's USB-C) exit the bottom.

## Check before printing
- **UPS board is a placeholder** (70 × 40 mm, ports on one long edge, 4 holes on 62 × 32 mm). Measure the
  UPS you buy (it must deliver 5 V / 5 A, or 5 V / 3 A with the Pi's USB current limit) and edit `bay_contents()`
  and the `ups` standoffs / `upsio` openings in `build_pi5_vesa_mount.py`.
- The 18650 holder is the standard 2-cell side-by-side size; adjust `BATT` if yours differs.
- The original wall plate has a tiny sliver flaw at one slot end; the export closes it automatically.

## Renders
`renders/01_pi5_mount_exploded.png`, `02_monitor_front_vers_console.png` (VERS console on a 24" mock monitor),
`03_monitor_rear_mount.png`, `04_mount_closeup.png`.
