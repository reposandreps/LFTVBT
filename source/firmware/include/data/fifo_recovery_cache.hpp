#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>

namespace vbt {

// No platform dependencies: this core is independently tested on the host.
// It does not lock itself. Firmware holds the same mutex during EVERY call.
// Storage and record-index arrays are externally owned, allocated once in
// ESP32-S3 PSRAM. Never call methods while copying/sending a BLE notification.
class FifoRecoveryCache {
public:
  static constexpr size_t kBytes = 1u << 21;       // two MiB, no flash writes
  static constexpr size_t kRecords = 8192;         // proportional anchor capacity for the larger byte ring
  struct Anchor {
    uint32_t fifo_read_end_us = 0;
    uint32_t sensor_tick24 = 0;
    uint32_t sensor_read_start_us = 0;
    uint32_t sensor_read_end_us = 0;
  };
  struct Record {
    uint64_t start = 0;
    uint32_t storage_index = 0;
    uint16_t size = 0;
    uint16_t reserved = 0;
    Anchor anchor{};
  };
  struct Fragment {
    uint64_t start = 0;
    uint64_t record_start = 0;
    Anchor anchor{};
    uint16_t length = 0;
  };
  struct Snapshot {
    uint64_t session = 0;
    uint64_t oldest = 0;
    uint64_t produced = 0;
    uint64_t acknowledged = 0;
    uint32_t crc32 = 0;
    uint32_t dropped_bytes = 0;
    size_t bytes_used = 0;
    size_t records_used = 0;
    bool overflow = false;
  };

  bool bind(uint8_t* storage, size_t capacity, Record* index, size_t record_capacity) {
    if (!storage || !index || capacity == 0 || capacity > UINT32_MAX ||
        record_capacity == 0 || record_capacity > UINT32_MAX) return false;
    data_ = storage;
    records_ = index;
    capacity_ = capacity;
    record_capacity_ = record_capacity;
    return true;
  }

  bool start(uint64_t new_session) {
    if (!data_ || !records_ || new_session == 0) return false;
    clear();
    session_ = new_session;
    return true;
  }

  // Caller must authorize terminal-invalid discard under the cache mutex.
  // Session zero is unbound, not a successfully completed trial.
  void clear() {
    session_ = 0;
    oldest_ = produced_ = ack_ = 0;
    crc_ = 0xFFFFFFFFu;
    dropped_ = 0;
    write_pos_ = record_head_ = record_count_ = bytes_used_ = 0;
    overflow_ = false;
  }

  bool append(const uint8_t* bytes, size_t count, const Anchor& anchor) {
    if (!session_ || !bytes || count == 0 || count > UINT16_MAX ||
        count > capacity_ || produced_ > UINT64_MAX - count ||
        record_count_ >= record_capacity_ || count > capacity_ - bytes_used_ ||
        overflow_) {
      overflow_ = true; // sticky; the recording cannot be certified complete
      if (count <= UINT32_MAX - dropped_) dropped_ += uint32_t(count);
      else dropped_ = UINT32_MAX;
      return false;
    }
    Record& rec = records_[(record_head_ + record_count_) % record_capacity_];
    rec.start = produced_;
    rec.storage_index = uint32_t(write_pos_);
    rec.size = uint16_t(count);
    rec.anchor = anchor;
    size_t n1 = (count < capacity_ - write_pos_) ? count : capacity_ - write_pos_;
    std::memcpy(data_ + write_pos_, bytes, n1);
    if (count > n1) std::memcpy(data_, bytes + n1, count - n1);
    for (size_t i = 0; i < count; ++i) {
      crc_ ^= bytes[i];
      for (unsigned bit = 0; bit < 8; ++bit)
        crc_ = (crc_ >> 1) ^ (0xEDB88320u & (0u - (crc_ & 1u)));
    }
    write_pos_ = (write_pos_ + count) % capacity_;
    produced_ += count;
    bytes_used_ += count;
    ++record_count_;
    return true;
  }

  bool acknowledge(uint64_t session, uint64_t next) {
    // Reject stale sessions, rewinds, ACKs ahead of what was captured.
    if (!session_ || session != session_ || next < ack_ || next > produced_) return false;
    ack_ = next;
    // Reclaim whole records only. Partial record remains until fully ACKed.
    while (record_count_ > 0) {
      const Record& r = records_[record_head_];
      if (r.start + r.size > next) break;
      bytes_used_ -= r.size;
      record_head_ = (record_head_ + 1) % record_capacity_;
      --record_count_;
    }
    oldest_ = record_count_ ? records_[record_head_].start : produced_;
    return true;
  }

  bool canResume(uint64_t session, uint64_t offset) const {
    return session != 0 && session == session_ &&
           offset >= oldest_ && offset <= produced_ && !overflow_;
  }

  bool read(uint64_t session, uint64_t offset, size_t max_bytes,
            uint8_t* destination, Fragment& out) const {
    if (session != session_ || !destination || !max_bytes ||
        offset < oldest_ || offset >= produced_) return false;
    // Logical records remain ordered by immutable byte offset even after
    // the physical index ring wraps. Bound mutex hold time at 8192 records.
    size_t lo = 0, hi = record_count_;
    while (lo < hi) {
      const size_t i = lo + (hi - lo) / 2;
      const Record& rec = records_[(record_head_ + i) % record_capacity_];
      if (offset < rec.start) { hi = i; continue; }
      if (offset >= rec.start + rec.size) { lo = i + 1; continue; }
      const size_t intra = size_t(offset - rec.start);
      const size_t available = rec.size - intra;
      const size_t take = max_bytes < available ? max_bytes : available;
      const size_t pos = (size_t(rec.storage_index) + intra) % capacity_;
      const size_t first = take < capacity_ - pos ? take : capacity_ - pos;
      std::memcpy(destination, data_ + pos, first);
      if (take > first) std::memcpy(destination + first, data_, take - first);
      out.start = offset;
      out.record_start = rec.start;
      out.anchor = rec.anchor;
      out.length = uint16_t(take);
      return true;
    }
    return false;
  }

  Snapshot snapshot() const {
    Snapshot state{};
    state.session = session_;
    state.oldest = oldest_;
    state.produced = produced_;
    state.acknowledged = ack_;
    state.crc32 = crc_ ^ 0xFFFFFFFFu;
    state.dropped_bytes = dropped_;
    state.bytes_used = bytes_used_;
    state.records_used = record_count_;
    state.overflow = overflow_;
    return state;
  }

private:
  uint8_t* data_ = nullptr;
  Record* records_ = nullptr;
  size_t capacity_ = 0, record_capacity_ = 0;
  uint64_t session_ = 0, oldest_ = 0, produced_ = 0, ack_ = 0;
  uint32_t crc_ = 0xFFFFFFFFu, dropped_ = 0;
  size_t write_pos_ = 0, record_head_ = 0, record_count_ = 0, bytes_used_ = 0;
  bool overflow_ = false;
};

static_assert(sizeof(FifoRecoveryCache::Anchor) == 16, "anchor size changed");
static_assert(sizeof(FifoRecoveryCache::Record) == 32, "record size changed");
} // namespace vbt