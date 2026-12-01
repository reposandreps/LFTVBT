#pragma once
#include <atomic>
#include "data/fifo_recovery_cache.hpp"

namespace vbt {
// Only the sensor task reads the driver's lifetime counter. Count errors
// during this recording, not idle drains or a previously failed recording.
// START and DISCARD reset at the existing sensorBoundary.
class CaptureBusErrors {
 public:
  void recordDrain(bool recording, uint32_t before, uint32_t after) {
    if(recording) count_.fetch_add(after-before);
  }
  void clear() { count_.store(0); }
  uint32_t count() const { return count_.load(); }
 private:
  std::atomic<uint32_t> count_{0};
};

inline bool canDiscardInvalid(uint8_t mode,const FifoRecoveryCache::Snapshot& state,
                              uint64_t session,uint64_t offset,uint32_t sourceDropped) {
  // Already terminal-invalid, never a valid retained session or IMU fault.
  return mode==4 && state.session && state.session==session &&
      offset==state.produced && (state.overflow||sourceDropped);
}

inline bool canAcceptCalibration(uint8_t mode,bool calibration,const FifoRecoveryCache::Snapshot& state,
                                 uint64_t session,uint64_t offset,uint32_t busErrors,uint32_t sourceDropped) {
  return mode==5 && calibration && state.session && state.session==session &&
      offset==state.produced && state.produced==state.acknowledged &&
      !state.overflow && !state.dropped_bytes && !busErrors && !sourceDropped;
}
}
