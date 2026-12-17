#pragma once
/*
 * Site settings for the Wi-Fi MQTT gateway build (lora_bridge_v2_backup_mqtt).
 * Copy this file to common/VersSecrets.h and fill in your network. VersSecrets.h is git-ignored;
 * without it the firmware builds with these placeholder values.
 */
#define WIFI_SSID          "VERS_EMERGENCY_NET"
#define WIFI_PASS          "change-me"
#define MQTT_BROKER_IP     "192.168.1.10"
