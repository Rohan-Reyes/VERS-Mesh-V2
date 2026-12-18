#pragma once
/*
 * VERS network key (HMAC-SHA256, 32 bytes). Every node of one barangay network must carry the same key.
 *
 * THIS IS A PUBLIC DEMO KEY, used only when common/VersNetKey.local.h does not exist. Before any real
 * deployment, generate a private key:
 *     python tools/gen_netkey.py
 * It writes common/VersNetKey.local.h, which is git-ignored and is used automatically by every build.
 * Flash all nodes of one network from the same key file, and keep it out of shared packages.
 */
#include <stdint.h>

#define VERS_NET_KEY_IS_DEFAULT 1

static const uint8_t VERS_NET_KEY[32] = {
    0x56, 0x45, 0x52, 0x53, 0x2D, 0x44, 0x45, 0x4D, 0x4F, 0x2D, 0x4B, 0x45, 0x59, 0x2D, 0x43, 0x48,
    0x41, 0x4E, 0x47, 0x45, 0x2D, 0x4D, 0x45, 0x2D, 0x42, 0x45, 0x46, 0x4F, 0x52, 0x45, 0x21, 0x21};

// Expected tag for vers_sec::selfTest() (fixed test vector from tests/test_vers_auth.py, independent of the key above)
#define VERS_AUTH_SELFTEST_TAG {0x52, 0xFD, 0xB1, 0x2C, 0x46, 0x71, 0x97, 0x28}
