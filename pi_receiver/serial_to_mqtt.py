#!/usr/bin/env python3
"""
VERS Mesh V2 - Raspberry Pi USB-Serial <-> MQTT Bridge (application-level acknowledgements)

Receiver Node -> Pi:   PI_MQTT:{"topic":..., "ack":<id>, "payload":{...}}
Pi -> Receiver Node:   PI_ACK:<id>   only after the broker confirms the publish (QoS 1 PUBACK),
                       PI_HB         every 2 s while the broker connection is up,
                       PI_CMD:<json> for vers/cmd/+ messages from the dashboard.
The receiver keeps every alert (ack > 0) in its store-and-forward queue and re-sends it until PI_ACK arrives,
so a broker or Pi outage delays alerts instead of losing them. Routine telemetry uses ack 0 (no retry).

Usage:
  pip install pyserial paho-mqtt
  python3 serial_to_mqtt.py --port /dev/ttyACM0 --broker <broker-ip> [--log delivery_log.csv]
"""
import argparse
import csv
import json
import threading
import time

HB_INTERVAL_S = 2.0


def parse_line(line):
    """Return (topic, ack_id, payload_json) for a PI_MQTT line, else None. Pure function for tests."""
    if not line.startswith("PI_MQTT:"):
        return None
    env = json.loads(line[len("PI_MQTT:"):])
    return env["topic"], int(env.get("ack", 0) or 0), json.dumps(env["payload"], separators=(",", ":"))


def main():
    parser = argparse.ArgumentParser(description="VERS V2 USB-Serial <-> MQTT Bridge")
    parser.add_argument("--port", default="/dev/ttyACM0", help="Serial port of Receiver Node")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate")
    parser.add_argument("--broker", default="localhost", help="Mosquitto broker IP (m700 or localhost)")
    parser.add_argument("--mqtt-port", type=int, default=1883, help="Mosquitto port")
    parser.add_argument("--log", default="", help="optional CSV of every delivery (for PDR / latency analysis)")
    args = parser.parse_args()

    import paho.mqtt.client as mqtt     # imported here so parse_line() can be unit-tested without hardware libs
    import serial

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser_lock = threading.Lock()
    connected = threading.Event()
    pending_mid = {}            # MQTT message id -> receiver ack id
    log_f = open(args.log, "a", newline="") if args.log else None
    log = csv.writer(log_f) if log_f else None
    if log and log_f.tell() == 0:
        log.writerow(["pi_time", "topic", "ack_id", "event", "origin", "msg_ctr", "gw", "gw_rx_ms"])

    def ser_write(text):
        with ser_lock:
            ser.write((text + "\n").encode("utf-8"))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="vers-pi-serial-bridge")

    def on_connect(c, userdata, flags, reason_code, properties=None):
        print(f"[MQTT] Connected to {args.broker}:{args.mqtt_port} (rc={reason_code})")
        c.subscribe("vers/cmd/+")
        connected.set()

    def on_disconnect(c, userdata, flags, reason_code, properties=None):
        connected.clear()
        print(f"[MQTT] Disconnected (rc={reason_code}); receiver will hold alerts until the broker is back")

    def on_publish(c, userdata, mid, reason_code=None, properties=None):
        ack_id = pending_mid.pop(mid, 0)
        if ack_id:
            ser_write(f"PI_ACK:{ack_id}")       # confirmed by the broker, not just written to a socket
            if log:
                log.writerow([f"{time.time():.3f}", "", ack_id, "acked", "", "", "", ""])

    def on_message(c, userdata, msg):
        try:
            text = msg.payload.decode("utf-8").strip()
            ser_write(f"PI_CMD:{text}")
            print(f"[MQTT->SER] {msg.topic}: {text}")
        except Exception as e:
            print(f"[MQTT->SER ERR] {e}")

    def heartbeat():
        while True:
            if connected.is_set():
                ser_write("PI_HB")
            time.sleep(HB_INTERVAL_S)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_publish = on_publish
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    client.connect_async(args.broker, args.mqtt_port, keepalive=30)
    client.loop_start()
    threading.Thread(target=heartbeat, daemon=True).start()

    print(f"[SER] Listening on {args.port} @ {args.baud}...")
    try:
        while True:
            raw = ser.readline()
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if line.startswith("PI_MQTT:"):
                try:
                    topic, ack_id, payload = parse_line(line)
                    if not connected.is_set():
                        continue                    # no ACK -> the receiver retries later
                    info = client.publish(topic, payload, qos=1 if ack_id else 0)
                    if ack_id:
                        pending_mid[info.mid] = ack_id
                    if log:
                        p = json.loads(payload)
                        log.writerow([f"{time.time():.3f}", topic, ack_id, "published", p.get("origin", ""),
                                      p.get("msg_ctr", ""), p.get("gw", ""), p.get("gw_rx_ms", "")])
                    print(f"[SER->MQTT] {topic} ack={ack_id}: {payload}")
                except Exception as e:
                    print(f"[PARSE ERR] {e} | line={line}")
            elif line:
                print(f"[NODE] {line}")
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        ser.close()
        if log_f:
            log_f.close()


if __name__ == "__main__":
    main()
