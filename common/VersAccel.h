#pragma once
/*
 * Minimal accelerometer driver for VERS V2 nodes (no external library).
 *
 *   SC7A20  (on the unified PCB, I2C 0x18 with SDO->GND; LIS2DH-compatible registers, WHO_AM_I 0x11)
 *   LIS2DH12 / LIS3DH (same register set, WHO_AM_I 0x33)  — drop-in alternates
 *   MPU6050 (GY-521 breakout at 0x68)                       — for breadboard testing only
 *
 * All parts are configured for +/-4 g, ~100 Hz output so the 20 Hz seismic filter sees fresh data.
 */
#include <Arduino.h>
#include <Wire.h>

namespace vers_accel {

enum class Chip : uint8_t { NONE, SC7A20, LIS2DH, MPU6050 };

class Accel {
public:
    bool begin(TwoWire& w = Wire) {
        wire_ = &w;
        for (uint8_t addr : {0x18, 0x19}) {
            uint8_t who = 0;
            if (readReg(addr, 0x0F, who) && (who == 0x11 || who == 0x33)) {
                addr_ = addr;
                chip_ = (who == 0x11) ? Chip::SC7A20 : Chip::LIS2DH;
                writeReg(0x20, 0x57);  // CTRL_REG1: 100 Hz, XYZ enabled, normal mode
                writeReg(0x23, 0x98);  // CTRL_REG4: BDU, +/-4 g, high resolution
                return true;
            }
        }
        for (uint8_t addr : {0x68, 0x69}) {
            uint8_t who = 0;
            if (readReg(addr, 0x75, who) && (who == 0x68 || who == 0x70 || who == 0x72)) {
                addr_ = addr;
                chip_ = Chip::MPU6050;
                writeReg(0x6B, 0x00);  // wake
                writeReg(0x1C, 0x08);  // ACCEL_CONFIG: +/-4 g
                writeReg(0x1A, 0x03);  // DLPF ~44 Hz
                return true;
            }
        }
        chip_ = Chip::NONE;
        return false;
    }

    Chip chip() const { return chip_; }
    bool ok() const { return chip_ != Chip::NONE; }

    const char* name() const {
        switch (chip_) {
            case Chip::SC7A20:  return "SC7A20";
            case Chip::LIS2DH:  return "LIS2DH";
            case Chip::MPU6050: return "MPU6050";
            default:            return "NONE";
        }
    }

    // Acceleration in g on each axis. Returns false on an I2C error.
    bool read(float& x, float& y, float& z) {
        uint8_t b[6];
        if (chip_ == Chip::MPU6050) {
            if (!readBlock(0x3B, b, 6)) return false;
            x = static_cast<int16_t>((b[0] << 8) | b[1]) / 8192.0f;
            y = static_cast<int16_t>((b[2] << 8) | b[3]) / 8192.0f;
            z = static_cast<int16_t>((b[4] << 8) | b[5]) / 8192.0f;
            return true;
        }
        if (chip_ == Chip::NONE) return false;
        if (!readBlock(0x28 | 0x80, b, 6)) return false;  // auto-increment
        // 12-bit left-justified, +/-4 g high-res: 2 mg/LSB
        x = (static_cast<int16_t>((b[1] << 8) | b[0]) >> 4) * 0.002f;
        y = (static_cast<int16_t>((b[3] << 8) | b[2]) >> 4) * 0.002f;
        z = (static_cast<int16_t>((b[5] << 8) | b[4]) >> 4) * 0.002f;
        return true;
    }

    // Vector magnitude in g (1.0 at rest).
    float magnitude() {
        float x, y, z;
        if (!read(x, y, z)) return 1.0f;
        return sqrtf(x * x + y * y + z * z);
    }

private:
    bool readReg(uint8_t addr, uint8_t reg, uint8_t& val) {
        wire_->beginTransmission(addr);
        wire_->write(reg);
        if (wire_->endTransmission(false) != 0) return false;
        if (wire_->requestFrom(addr, static_cast<uint8_t>(1)) != 1) return false;
        val = wire_->read();
        return true;
    }
    bool writeReg(uint8_t reg, uint8_t val) {
        wire_->beginTransmission(addr_);
        wire_->write(reg);
        wire_->write(val);
        return wire_->endTransmission() == 0;
    }
    bool readBlock(uint8_t reg, uint8_t* buf, uint8_t n) {
        wire_->beginTransmission(addr_);
        wire_->write(reg);
        if (wire_->endTransmission(false) != 0) return false;
        if (wire_->requestFrom(addr_, n) != n) return false;
        for (uint8_t i = 0; i < n; ++i) buf[i] = wire_->read();
        return true;
    }

    TwoWire* wire_ = nullptr;
    uint8_t addr_ = 0;
    Chip chip_ = Chip::NONE;
};

}  // namespace vers_accel
