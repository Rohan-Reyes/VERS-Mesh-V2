# 05 — Response to the DepEd RSTF-NCR technical evaluation

Source: *VERS_Technical_Evaluation_and_Recommendations_DEPED-RSTF-NCR.pdf* (11 pp., judge: RIMT Robotics Team
Category). Part A lists what was changed in hardware and software (2026-12-17). Part B is the list of edits still
needed **in the research paper**. Nothing in Part A has been tested on physical hardware yet: "verified" below means
compiled for the ESP32-C3 and/or passed the automated tests in `tests/`.

---

## Part A — Hardware and software changes made

| # | Evaluation item (page) | What changed | Files | Verified by |
|---|---|---|---|---|
| A1 | 10. Cybersecurity, forged alerts (p. 5) | Every ESP-NOW and LoRa frame now carries origin MAC + 32-bit counter + 8-byte truncated HMAC-SHA256 tag. Forged, tampered, origin-spoofed and replayed frames are rejected at every node; a reboot starts a new counter epoch stored in NVS. Boot self-test checks the HMAC against a reference vector. Demo key + `tools/gen_netkey.py` for a private key. | `common/VersSecurity.h`, `common/VersNetKey.h`, `tools/gen_netkey.py`, all 3 `.ino` | `tests/test_vers_auth.py` (seal/verify, tamper, wrong key, origin spoof, replay, reboot epoch); all firmware compiles |
| A2 | 2. Self-healing communication (p. 2) | Gateway roles: **primary** sends a signed heartbeat every 1.5 s; a **backup** gateway takes over after 4.5 s of silence (target < 5 s) and publishes `vers/gateway/<tag>` with the measured `recovery_ms`, then hands back when the primary and its host return. New build target `lora_bridge_v2_backup_mqtt` (Wi-Fi/MQTT backup). | `VERS_LoRaBridge_V2.ino`, `common/VersMeshProtocol.h`, `platformio.ini` | compiles (primary + backup builds) |
| A3 | 2. Application-level acknowledgements, retries, local storage of undelivered messages (p. 2) | Alerts bound for the server are queued on the receiver (16 slots) and re-sent every 3 s until the Pi confirms the broker accepted them (MQTT QoS 1 PUBACK → `PI_ACK:<id>`). If the Pi/broker is down, alerts are held, not lost. Pi sends `PI_HB` every 2 s so router / gateway / server outages are distinguishable. | `VERS_LoRaBridge_V2.ino`, `pi_receiver/serial_to_mqtt.py` | `tests/test_vers_tools.py` (parser); compiles |
| A4 | 2. Duplicate suppression (p. 2) | The per-origin counter check doubles as duplicate suppression across mesh and LoRa paths (a second copy is a replay). Every backend message carries `origin`, `msg_ctr`, `gw`, `gw_rx_ms` for server-side de-duplication and timing. | same | `tests/test_vers_auth.py` |
| A5 | 4. Strict-AND fire logic (p. 3) | Weighted fusion score 0–100 (temperature rise 40, humidity drop 25, heating rate 20, persistence 15) with bands Normal/Advisory/Warning/Critical. The original strict-AND rule is kept as an override (score ≥ 80), so a low score can never suppress it. Score is sent as `risk_score`. | `common/VersRisk.h`, Home `.ino`, bridge JSON | `tests/test_vers_tools.py::test_fire_score_properties` (Python mirror) |
| A6 | 4. Time-window earthquake consensus with healthy nodes (p. 3) | m700 change prepared, **not deployed**: system-wide warning only if distinct nodes shake within **3.0 s**; quorum = 3, or all healthy nodes (min 2) when fewer are online; replaces the 60 s bucket. | `backend/eq_consensus.py`, `backend/apply_eq_consensus.py` | `tests/test_eq_consensus.py` (6 cases incl. the 0/22/48 s false-alarm case), `tests/test_apply_eq_consensus.py` |
| A7 | 7. Flood rate of rise + time to threshold (p. 4) | Env node computes rate of rise (cm/min, 60 s window) and seconds until the warning depth; raises an early "FLOOD ETA" warning when < 10 min away. Sent as `rise_cm_min`, `eta_warning_s`. | Env `.ino`, `common/VersRisk.h` | compiles |
| A8 | 9. Power-aware reporting, watchdog recovery, battery monitoring (p. 5) | Task watchdog (15 s) on all nodes, reset reason printed at boot; on battery < 20 % routine reports slow 3× while alerts stay immediate; battery read from the on-board divider and reported as `batt_mv`. | `common/VersSystem.h`, all `.ino` | compiles |
| A9 | 9. Two-cell charging safety — TP4056 across 2S (pp. 5–6) | V2 hardware uses a **TP5100 in 2S mode** (12 V input) with a separate 2S pack, slide switch and blocking diode (done in rev 2.1 board). | `hardware/vers_board_netlist.py` | KiCad DRC + route check PASS |
| A10 | 9. Raspberry Pi backup power, enclosures, custom PCB (p. 5) | Pi 5 VESA mount rev B with a receiver + 2×18650 UPS bay; custom 2-layer carrier PCB (rev 2.1); printable node enclosures. | `hardware/pi5_vesa_mount/`, `hardware/kicad_v2/`, `hardware/enclosure/` | watertight STLs, DRC |
| A11 | IV. Reproducible code, firmware versions (pp. 6, 8) | The PlatformIO project never built before (`src_dir` missing, Arduino-ESP32 3.x library names); fixed. Firmware version `2.2.0` printed at boot. | `platformio.ini`, `src/*_main.cpp`, `common/VersMeshProtocol.h` | all 4 targets build: Home 81 %, Env 79 %, bridge 82 % flash |
| A12 | IV. Evidence tooling (pp. 6–8) | `tools/vers_analysis.py`: confusion matrix, sensitivity/specificity/precision/F1 with Wilson 95 % CIs, timing breakdown (stimulus → detection → alert), application-level PDR per origin from signed counters, battery endurance logging/summary. Pi bridge can log every delivery (`--log`). | `tools/vers_analysis.py`, `pi_receiver/serial_to_mqtt.py` | `tests/test_vers_tools.py` (reproduces the evaluation's 83.9–100 % interval) |

**Not done here (needs a decision, parts or a team):** V.E.R.S.-BOT robot (item 1), physical actuators — siren / pump / floodgate (item 3), safety-validated offline AI pipeline on m700 (item 5), A*/Dijkstra evacuation routing (item 6), structured household SOS types with incident status (item 8), deploying A6 to m700 (live server — needs your go-ahead), choosing the real UPS board.

**Known limits to state honestly:** frames are authenticated, not encrypted; a receiver that reboots forgets counters, so one old frame per origin could be accepted once until that origin sends a newer frame; the demo key is public until `gen_netkey.py` is run; risk-score weights are uncalibrated starting values.

### How to produce the numbers the paper needs
- **Gateway failover (target < 5 s):** run primary (Pi receiver) + backup (`lora_bridge_v2_backup_mqtt`), unplug the primary 20×; read `recovery_ms` from `vers/gateway/<backup-tag>` each time; report mean, SD, max.
- **Application-level PDR:** run `serial_to_mqtt.py --log delivery.csv` during the endurance test, then `python tools/vers_analysis.py delivery delivery.csv` (per-origin expected vs received from counters, with CI).
- **Detection trials:** fill a `trials.csv` (positive *and* negative controls: cooking fumes, steam, door slams, footsteps …), then `python tools/vers_analysis.py trials trials.csv`.
- **Battery-only endurance:** `python tools/vers_analysis.py record power.csv --broker <ip>` with solar disconnected, then `… power power.csv`.
- **Security demo:** flash one node with a different key from `gen_netkey.py`; its frames are logged as `[AUTH] rejected BAD_TAG` while valid alerts keep flowing; `auth_rejected` is counted in `vers/gateway/<tag>`.

---

## Part B — Edits to make in the research paper

Page numbers refer to the 42-page manuscript reviewed by the judge.

### B1. Corrections the judge flagged (must fix)
1. **p. 9–10 — "no single point of failure".** Remove the claim, or replace it with the measured backup-gateway recovery (A2) once tested: "When the primary gateway was disconnected, the backup gateway resumed delivery after X ± Y s (n = 20)."
2. **p. 14 — "hallucinations are eliminated".** Replace with: "Reference-grounded prompting is intended to reduce unsupported outputs; hazard decisions are made by deterministic rules, and AI output is limited to summaries." Do not claim elimination.
3. **p. 17 and 33 — TP4056 with two series 18650 cells.** Replace with the V2 power design: TP5100 (2S, 8.4 V) charging from 12 V, protected 2S pack, Mini560 buck, SS34 blocking diode. If the original prototype really used TP4056 across 2S, say so in limitations and that it was replaced for safety.
4. **p. 20 — fire procedure.** Add number of trials, stimulus, distance, ambient conditions, calibration, instruments and safety supervision.
5. **p. 24 — hybrid PDR not separated by link.** Report ESP-NOW, LoRa and application-level (end-to-end, A12) delivery separately.
6. **p. 25 and 35 — fire detection 3.43 s vs 1.06 s.** Recheck both against the raw timestamps and report one figure with its definition (stimulus → detection, or detection → alert).
7. **p. 25 — graph with mixed units.** Split into separate plots: packet counts, PDR, time, latency.
8. **p. 27 — no power data.** Add battery voltage/current/energy and solar input curves, battery-only and solar-assisted, per node, gateway and server.
9. **p. 28 — all null hypotheses rejected.** Either run the matched comparison (Wi-Fi vs ESP-NOW only vs LoRa only vs hybrid vs hybrid + failover) or change the conclusion to "not yet tested".
10. **p. 33–37 — perfect results.** Give raw data, trial counts, negative controls and confidence intervals (e.g. 20/20 is 100 % observed but 83.9–100 % at 95 %).
11. **p. 34, Appendix B.1 — 15.3 … 1.1 Mbps at 10–70 m.** These cannot be LoRa (SX1276 at SF10/125 kHz is about 1 kbps) or typical ESP-NOW (1 Mbps PHY). Identify protocol, payload, radio settings and method, or remove the table. Distinguish PHY bitrate from application throughput.
12. **p. 39–42 — pseudocode only.** Point to the repository: firmware v2.2.0 (PlatformIO, builds for 4 targets), KiCad rev 2.1 schematic/PCB, test scripts, analysis tools.
13. **p. 31 — reference marked "needs verification".** Verify or remove; check every DOI.

### B2. Numbers to reconcile (p. 8 of the evaluation)
- Trial count: 240 claimed vs 241-row log vs 220 in the displayed groups — explain (header row? excluded trials?).
- Packet delivery: use one rounding everywhere (99.99986 %).
- AI time: 2–2.5 s range vs 2.27 s mean — state both with n and SD.
- Define timing boundaries: stimulus onset → sensor detection → node verification → gateway receipt → server receipt → AI completion → alert receipt. The new messages carry `gw_rx_ms` and counters to support this.

### B3. Language (replace informal phrases)
| Current | Replace with |
|---|---|
| The network refuses to die. | The network demonstrated operational continuity under tested conditions. |
| Battery drain? Barely noticeable. | Power consumption was quantified (see Section X). |
| Hallucinations are eliminated. | Reference-grounded prompting is intended to reduce unsupported outputs. |
| Basic dumb sensors | Conventional single-threshold detection systems |
| The hybrid mesh destroys standard Wi-Fi setups. | Comparative testing is required to establish performance differences. |
| The hardware worked flawlessly. | No failures were recorded under the specified experimental conditions. |

### B4. Update the system description to match V2 (new sections / revised text)
- **Hardware:** unified ESP32-C3-WROOM-02 carrier PCB (rev 2.1, 100 × 70 mm, 2-layer, DRC-clean), role-populated as Home / Environmental / Extender / Pi Receiver; SC7A20 accelerometer; battery sense divider; TP5100 2S charging.
- **Earthquake wording:** the accelerometer provides *vibration detection*; describe the two-stage method (≥ 3 jerk hits in 500 ms at the node; ≥ 3 healthy nodes within 3.0 s at the server). Do not call it earthquake prediction or seismic intensity measurement.
- **Security:** authenticated frames (HMAC-SHA256, 64-bit tag, per-origin counters), replay rejection; authentication, not encryption; private key per deployment.
- **Resilience:** primary/backup gateways with heartbeat failover, application-level acknowledgements, store-and-forward queue, duplicate suppression.
- **Risk scoring:** weighted fusion with strict-AND override; flood rate-of-rise and time-to-threshold early warning. Present the weights as initial values to be calibrated, and compare against the old strict-AND rule on the same trials.
- **Power:** watchdog recovery, low-battery reporting mode; Raspberry Pi UPS (state the actual UPS used).
- **AI:** describe the AI as summarisation/translation after a deterministic safety engine, with a timeout and template fallback (only once that is implemented on m700).

### B5. Methods and results to add
- Matched comparison experiment design and results (evaluation IV.1).
- Expanded trials with negative controls; confusion matrices; sensitivity, specificity, precision, F1 with 95 % CIs; response-time distributions (IV.2).
- Gateway failover recovery time (n ≥ 20), backend-outage store-and-forward test (alerts delivered after the broker returns, none lost).
- Security test: unregistered/wrong-key node rejected while valid alerts are delivered (count both).
- Battery-only endurance per node type, solar-assisted endurance.
- Scalability: 3, 5, 10, 20 nodes.
- Limitations section: authentication without encryption, uncalibrated weights, no robot/actuators yet (if still true), local radio compliance, results from a controlled environment.

### B6. Document hygiene
- Update the table of contents, section numbering, figure captions, chart labels and character encoding.
- Remove personal contact details from public exhibits and shared research packages.
- Add a BOM in pesos, installation/maintenance cost and DRRM feedback plan (evaluation "Practical deployment considerations").
