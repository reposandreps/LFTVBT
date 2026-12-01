#pragma once
#include <stdint.h>

// Pure source-state projection; FINISHED is device ACK, never host CRC.
// Calibration success is an explicit optional collector confirmation.
namespace vbt {
constexpr uint16_t color565(uint32_t rgb) {
  return uint16_t(((rgb >> 8) & 0xf800) | ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 0x001f));
}
constexpr uint16_t kNavy=color565(0x001c35), kCyan=color565(0x00b9f4),
  kYellow=color565(0xffdf5a), kWhite=color565(0xf0f8ff),
  kMuted=color565(0x96b7cb), kStroke=color565(0x20516d), kRed=color565(0xff5555);
enum class CaptureLayout : uint8_t { Message, Stream, Calibration, CalibrationAccepted };
struct CaptureStatusView {
  const char* headline;
  const char* detail;
  uint8_t size;
  uint16_t accent;
  CaptureLayout layout;
};
inline CaptureStatusView captureStatusView(uint8_t mode, bool link,
                                           bool calibration=false, bool accepted=false) {
  using L=CaptureLayout;
  switch(mode) {
  case 0: return link ? CaptureStatusView{"READY","COLLECTOR CONNECTED",52,kCyan,L::Message}
                      : CaptureStatusView{"WAITING","CONNECT FROM APP",46,kYellow,L::Message};
  case 1: return calibration
      ? CaptureStatusView{"HOLD STILL",link?"ZEROING...":"BLE LOST / PSRAM CACHING",23,kCyan,L::Calibration}
      : CaptureStatusView{"RECORDING",link?"NOMINAL / RAW FIFO STREAM":"BLE LOST / PSRAM CACHING",61,link?kCyan:kYellow,L::Stream};
  case 2: return link ? CaptureStatusView{"FINALIZING","WAIT FOR ACK",36,kYellow,L::Message}
                      : CaptureStatusView{"WAITING","RECONNECT TO RECOVER",46,kYellow,L::Message};
  case 3: return {"IMU ERROR","RESTART REQUIRED",36,kRed,L::Message};
  case 4: return {"DATA LOST","RESET IN COLLECTOR",38,kRed,L::Message};
  case 5: return calibration&&accepted
      ? CaptureStatusView{"CALIBRATED","ZERO COMPLETE",23,kYellow,L::CalibrationAccepted}
      : CaptureStatusView{"FINISHED","BYTES ACKED",45,kYellow,L::Message};
  default: return {"UNKNOWN","RESTART REQUIRED",36,kRed,L::Message};
  }
}

// Wrap-safe timing. Display-only sleep must never change source state.
inline uint8_t collectorBrightness(uint32_t idleMs, bool active, bool booting) {
  return active ? 22 : booting ? 14 : idleMs>=180000 ? 0 : idleMs>=60000 ? 5 : 14;
}
}
