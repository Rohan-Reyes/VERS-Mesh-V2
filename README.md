# V.E.R.S. Mesh V2 — Complete Release Package

Self-contained **EspNowMesh + LoRa Extender + Raspberry Pi MQTT Bridge** package for **V.E.R.S.** (5-node NSTF demo & up to 50-node Barangay rollout), aligned with `m700` (`vers_system.py`).

## Documentation Index
- [01 — System Architecture, EspNowMesh & `m700` Parity](docs/01_SYSTEM_ARCHITECTURE_AND_MESH.md)
- [02 — Unified Hardware, Power Tree (`TP5100`/`Mini560`) & Pinout](docs/02_UNIFIED_HARDWARE_AND_PINOUT.md)
- [03 — Final NSTF 5-Node BOM & Cost Breakdown (₱2,859.00)](docs/03_FINAL_BOM_AND_COSTS.md)
- [3-Node Coincident Earthquake Consensus Plan](EARTHQUAKE_CONSENSUS_PLAN.md)
- [05 — Response to the DepEd RSTF-NCR evaluation + paper edit list](docs/05_EVALUATION_RESPONSE_AND_PAPER_EDITS.md)
- [Full-Spec vs. Hand-Solder BOM Spreadsheet](VERS_V2_BOM_Cost_Comparison.xlsx)

## Firmware & Software
- **EspNowMesh Library:** [lib/EspNowMesh/src](lib/EspNowMesh/src) (`MeshPacket.h`, `MeshRouter.h/.cpp`, `EspNowMesh.h/.cpp`)
- **Shared Binary Protocol:** [common/VersMeshProtocol.h](common/VersMeshProtocol.h)
- **Home Node V2:** [VERS_HomeNode_V2.ino](VERS_HomeNode_V2/VERS_HomeNode_V2.ino)
- **LoRa Bridge / Extender / Pi Receiver V2:** [VERS_LoRaBridge_V2.ino](VERS_LoRaBridge_V2/VERS_LoRaBridge_V2.ino)
- **Environment Outpost V2:** [VERS_EnvironmentNode_V2.ino](VERS_EnvironmentNode_V2/VERS_EnvironmentNode_V2.ino)
- **Raspberry Pi USB-Serial ↔ MQTT Bridge:** [serial_to_mqtt.py](pi_receiver/serial_to_mqtt.py)
- **Build Config:** [platformio.ini](platformio.ini)

## Hardware (KiCad 10, rev 2.2)
- **Single source of truth:** [hardware/vers_board_netlist.py](hardware/vers_board_netlist.py) → PCB, BOM/CPL, role variants, firmware pin check
- **Build board (place + autoroute + pours):** `"%LOCALAPPDATA%/Programs/KiCad/10.0/bin/python.exe" hardware/build_kicad_board.py`
- **Route / DRC / pin-conflict check:** `... hardware/check_routes.py` → [route_check_report.md](hardware/kicad_v2/route_check_report.md)
- **KiCad 3D renders (board + 4 roles):** `... hardware/render_kicad.py` → [hardware/renders/kicad](hardware/renders/kicad)
- **Enclosure (STLs + previews):** `blender -b --python hardware/build_enclosure_blender.py -- home|env` → [hardware/enclosure](hardware/enclosure), [hardware/renders/enclosure](hardware/renders/enclosure)
- **Firmware pins:** [common/VersBoardPins.h](common/VersBoardPins.h) · accelerometer driver: [common/VersAccel.h](common/VersAccel.h)
- `hardware/_superseded_v0/` keeps the rev 2.0 placeholder board for reference only (invented pads, not fabricable).

## Firmware build (PlatformIO)
- `python -m platformio run` builds `home_node_v2`, `env_node_v2`, `lora_bridge_v2` (primary gateway / Pi receiver) and `lora_bridge_v2_backup_mqtt` (Wi-Fi backup gateway). Firmware v2.3.0.
- **Site settings:** copy `common/VersSecrets.example.h` to `common/VersSecrets.h` (git-ignored) and set the Wi-Fi SSID/password and MQTT broker IP for the Wi-Fi gateway build. Generate a private network key with `python tools/gen_netkey.py`: the key in `common/VersNetKey.h` is a public demo key.
- Security: [common/VersSecurity.h](common/VersSecurity.h) (HMAC + replay protection). Generate a private key before deployment: `python tools/gen_netkey.py > common/VersNetKey.h`.
- Backend change prepared (not deployed): [backend/apply_eq_consensus.py](backend/apply_eq_consensus.py).

## Verification
- **4-Node & 50-Node Mesh Simulation:** `python tests/simulate_mesh.py` ([simulate_mesh.py](tests/simulate_mesh.py))
- **Auth / replay model:** `python tests/test_vers_auth.py` · **Earthquake consensus:** `python tests/test_eq_consensus.py`, `python tests/test_apply_eq_consensus.py` · **Analysis tools + risk score:** `python tests/test_vers_tools.py` · **GPS NMEA parser:** `python tests/test_vers_gps.py`
- **Evidence tools for the paper:** `python tools/vers_analysis.py trials|delivery|power|record …`
- **BOM Spreadsheet Generator:** `python build_bom_xlsx.py` ([build_bom_xlsx.py](build_bom_xlsx.py))
