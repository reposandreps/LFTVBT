#!/usr/bin/env python3
"""Capture raw BMI270 FIFO byte stream over BLE. No motion interpretation.

Output .fifo.bin preserves received FIFO bytes; .frames.csv contains
unmodified raw-axis frames; .packets.jsonl and .anchors.jsonl preserve the
sensor clock reference and host read timing without assigning per-frame times.
Any BLE packet-sequence loss invalidates stream continuity across that gap.
"""
import argparse
import asyncio
import csv
import datetime as dt
import json
import struct
import time
from pathlib import Path

from bleak import BleakClient, BleakScanner

SERVICE="137a4b00-42a6-44d6-987e-b310174d0001"
DATA="137a4b00-42a6-44d6-987e-b310174d0002"
CONTROL="137a4b00-42a6-44d6-987e-b310174d0003"
STATUS="137a4b00-42a6-44d6-987e-b310174d0004"
DIAGNOSTICS="137a4b00-42a6-44d6-987e-b310174d0005"
HEADER_V2=struct.Struct("<IIH")
HEADER_V3=struct.Struct("<IIIIIH")
STAT=struct.Struct("<BBH8IHH")
DIAG=struct.Struct("<BBH7I")
assert HEADER_V2.size==10 and HEADER_V3.size==22 and STAT.size==40 and DIAG.size==32

def unpack_packet(packet,protocol):
    """Return sequence, host FIFO read time, raw bytes and sensor anchor.

    V2 legacy packets have no sensor clock metadata. V3 adds a 24-bit Bosch
    sensor clock, bracketed by two ESP32 micros() readings on the same bus.
    """
    header=HEADER_V3 if protocol>=3 else HEADER_V2
    if len(packet)<header.size:
        raise ValueError("short notification")
    if protocol>=3:
        seq,fifo_us,sensor24,start_us,end_us,n=header.unpack_from(packet)
        anchor=(sensor24,start_us,end_us)
    else:
        seq,fifo_us,n=header.unpack_from(packet)
        anchor=None
    if n!=len(packet)-header.size:
        raise ValueError("bad notification length")
    if anchor is not None and anchor[0]>0xFFFFFF:
        raise ValueError("invalid sensor clock")
    return seq,fifo_us,bytes(packet[header.size:]),anchor


class SensorAnchorTracker:
    """Extend 24-bit sensor and 32-bit host counters within one capture.

    Output is FIFO-read ANCHOR metadata, not an exact timestamp for each frame.
    Reject implausibly large gaps instead of silently inventing elapsed ticks.
    """
    def __init__(self):
        self.last_key=None
        self.previous=None
        self.sensor_elapsed=0
        self.host_elapsed=0
        self.count=0
        self.bad=0
        self.spans=[]

    def observe(self,tick24,start_us,end_us,fifo_us):
        key=(tick24,start_us,end_us,fifo_us)
        if key==self.last_key:  # multiple BLE chunks from one FIFO read
            return None
        self.last_key=key
        span=(end_us-start_us)&0xFFFFFFFF
        if span>100000:  # 100ms I2C read indicates corrupt timing
            self.bad+=1
            return None
        mid=(start_us+span//2)&0xFFFFFFFF
        if self.previous is not None:
            last_tick,last_mid=self.previous
            dticks=(tick24-last_tick)&0xFFFFFF
            dhost=(mid-last_mid)&0xFFFFFFFF
            if dticks>0x800000 or dhost>30000000:
                self.bad+=1
                self.previous=(tick24,mid)
                return None
            self.sensor_elapsed+=dticks
            self.host_elapsed+=dhost
        self.previous=(tick24,mid)
        self.spans.append(span)
        self.count+=1
        return {"tick24":tick24,"sensor_ticks_since_first":self.sensor_elapsed,
                "host_us_since_first":self.host_elapsed,
                "sensor_read_span_us":span,
                "fifo_host_read_end_us":fifo_us,
                "sensor_host_mid_us32":mid}

    def summary(self):
        hz=(self.sensor_elapsed*1_000_000/self.host_elapsed
            if self.host_elapsed else None)
        return {"anchors":self.count,"invalid_anchors":self.bad,
                "sensor_ticks":self.sensor_elapsed,
                "host_elapsed_us":self.host_elapsed,
                "sensor_clock_hz":round(hz,2) if hz is not None else None,
                "max_sensor_read_us":max(self.spans,default=0)}

class FifoDecoder:
    LENGTHS={0x8C:13,0x84:7,0x88:7,0x44:4,0x40:2,0x48:5,0x80:2}
    def __init__(self,writer):
        self.writer=writer
        self.rest=bytearray()
        self.counts={}
        self.malformed=0
        self.skipped=0

    def discontinuity(self):
        # Never join an incomplete FIFO record across a lost BLE packet.
        self.rest.clear()

    def feed(self,payload,stamp,source_us):
        self.rest.extend(payload)
        while self.rest:
            tag=self.rest[0]&0xFC
            length=self.LENGTHS.get(tag)
            if length is None:
                self.malformed+=1
                del self.rest[:1]
                continue
            if len(self.rest)<length:break
            body=bytes(self.rest[1:length])
            del self.rest[:length]
            self.counts[tag]=self.counts.get(tag,0)+1
            values=[""]*6
            ticks=""
            skip=""
            if tag==0x8C:
                gyro=struct.unpack_from("<3h",body,0)
                acc=struct.unpack_from("<3h",body,6)
                values=list(acc)+list(gyro)
            elif tag==0x84:
                values[:3]=struct.unpack("<3h",body)
            elif tag==0x88:
                values[3:]=struct.unpack("<3h",body)
            elif tag==0x44:
                ticks=int.from_bytes(body,"little")
            elif tag==0x40:
                skip=body[0]
                self.skipped+=skip
            elif tag==0x80 and body!=b"\0":
                self.malformed+=1
            self.writer.writerow([stamp,source_us,hex(tag),*values,ticks,skip])

def integrity_failures(packet_count, byte_count, gaps, bad, decoder,
                       anchor_tracker, final_status):
    """Independent end-to-end checks. A complete output must not exit success
    just because the BLE subscription and file writes ended normally.
    """
    failures=[]
    if gaps: failures.append(f"{gaps} missing BLE packet sequences")
    if bad: failures.append(f"{bad} invalid BLE notifications")
    if decoder.skipped: failures.append(f"{decoder.skipped} FIFO skip frames")
    if decoder.malformed: failures.append(f"{decoder.malformed} malformed FIFO frames")
    if decoder.rest: failures.append(f"{len(decoder.rest)} trailing partial FIFO bytes")
    if anchor_tracker.bad: failures.append(f"{anchor_tracker.bad} invalid clock anchors")
    if final_status is None:
        failures.append("post-stop device counters not settled")
        return failures
    for field in ("failed_notify","queue_drops","bus_errors"):
        if final_status[field]:
            failures.append(f"device {field}={final_status[field]}")
    if final_status["mode"] != 0:
        failures.append(f"device mode={final_status['mode']} after stop")
    if final_status["queued_blocks"]:
        failures.append(f"device queued_blocks={final_status['queued_blocks']}")
    if final_status["sent_bytes"] != byte_count:
        failures.append(f"device sent_bytes={final_status['sent_bytes']} != received={byte_count}")
    if final_status["captured_bytes"] != final_status["sent_bytes"]:
        failures.append(f"device captured_bytes={final_status['captured_bytes']} != sent_bytes={final_status['sent_bytes']}")
    if final_status["packets_attempted"] != packet_count:
        failures.append(f"device packet attempts={final_status['packets_attempted']} != received={packet_count}")
    return failures


def diagnostic_qualification_failures(diagnostic, read_error=None):
    # Recoverable local BLE backpressure does not prove missing samples,
    # but prevents a strong zero-congestion transport qualification.
    failures=[]
    if read_error:
        failures.append(f"available diagnostic characteristic unreadable: {read_error}")
    if diagnostic is None:
        return failures  # Legacy v3 has no optional DIAG field.
    if diagnostic["version"] != 1:
        failures.append(f"unsupported diagnostics version {diagnostic['version']}")
    for field in ("retry_attempts","skipped_packets","skipped_bytes",
                  "async_tx_errors","terminal_failures"):
        if diagnostic[field]:
            failures.append(f"device diagnostic {field}={diagnostic[field]}")
    return failures


async def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--seconds",type=float,default=20)
    cli.add_argument("--prefix",type=Path,default=Path("fifo_800hz"))
    a=cli.parse_args()
    if a.seconds<=0:cli.error("--seconds must be positive")
    d=await BleakScanner.find_device_by_filter(
        lambda dev,advert:SERVICE in [s.lower() for s in advert.service_uuids],
        timeout=15)
    if d is None:raise SystemExit("OpenVBT-FIFO-RAW BLE service not found")
    a.prefix.parent.mkdir(parents=True,exist_ok=True)
    bin_path=a.prefix.with_suffix(".fifo.bin")
    csv_path=a.prefix.with_suffix(".frames.csv")
    index_path=a.prefix.with_suffix(".packets.jsonl")
    anchors_path=a.prefix.with_suffix(".anchors.jsonl")
    packets=bytes_rx=gaps=bad=0
    last_seq=None
    anchor_tracker=SensorAnchorTracker()
    protocol=None
    start=time.monotonic()
    final_status=None
    diagnostic=None
    diagnostic_read_error=None
    with bin_path.open("wb") as raw, csv_path.open("w",newline="") as csvfile, \
            index_path.open("w") as manifest, anchors_path.open("w") as anchors_file:
        writer=csv.writer(csvfile)
        writer.writerow(["recv_utc","fifo_host_read_us","fifo_header",
                         "ax","ay","az","gx","gy","gz","sensor_tick24","skip_frames"])
        decoder=FifoDecoder(writer)

        def receive(_sender,packet):
            nonlocal packets,bytes_rx,gaps,bad,last_seq
            try:
                seq,host_us,data,anchor=unpack_packet(packet,protocol)
            except ValueError:
                bad+=1;return
            if last_seq is not None and seq != (last_seq+1)&0xffffffff:
                gaps+=(seq-last_seq-1)&0xffffffff
                decoder.discontinuity()
            last_seq=seq
            stamp=dt.datetime.now(dt.timezone.utc).isoformat()
            entry={"seq":seq,"fifo_host_read_end_us":host_us,
                   "length":len(data),"recv_utc":stamp}
            if anchor is not None:
                tick24,start_us,end_us=anchor
                entry.update(sensor_tick24=tick24,
                             sensor_read_start_us=start_us,
                             sensor_read_end_us=end_us)
                new_anchor=anchor_tracker.observe(tick24,start_us,end_us,host_us)
                if new_anchor is not None:
                    anchors_file.write(json.dumps(new_anchor)+"\n")
            manifest.write(json.dumps(entry)+"\n")
            raw.write(data)
            decoder.feed(data,stamp,host_us)
            bytes_rx+=len(data);packets+=1

        async with BleakClient(d,timeout=20) as client:
            fields=["version","mode","configured_hz","captured_bytes",
                    "sent_bytes","packets_attempted","failed_notify",
                    "queue_drops","bus_errors","peak_fifo_bytes","uptime_ms",
                    "peer_mtu","queued_blocks"]
            def parse_status(data):
                if len(data)!=STAT.size:
                    raise ValueError(f"unexpected status length {len(data)}")
                return dict(zip(fields,STAT.unpack(data)))
            def print_status(label,data):
                status=parse_status(data)
                print(label,status)
                return status
            status=bytes(await client.read_gatt_char(STATUS))
            print_status("BEFORE",status)
            protocol=STAT.unpack(status)[0]
            if protocol not in (2,3):
                raise RuntimeError(f"Unsupported FIFO protocol {protocol}")
            await client.start_notify(DATA,receive)
            await client.write_gatt_char(CONTROL,b"S",response=True)
            print(f"RECORDING for {a.seconds:g} s")
            await asyncio.sleep(a.seconds)
            try:
                await client.write_gatt_char(CONTROL,b"X",response=True)
            except Exception as e:
                print("WARNING stop command failed, disconnect will stop:",e)
            # The device publishes STATUS approximately once per second.
            # Require ready/empty plus unchanged transfer counters across a
            # later status refresh; an immediate read can be stale (mode=1).
            deadline=time.monotonic()+6.0
            previous_signature=None
            previous_uptime=None
            last_status=None
            while time.monotonic()<deadline:
                try:
                    last_status=parse_status(bytes(await client.read_gatt_char(STATUS)))
                except Exception as e:
                    print("WARNING final status read:",e)
                    break
                signature=tuple(last_status[k] for k in (
                    "mode","captured_bytes","sent_bytes","packets_attempted",
                    "failed_notify","queue_drops","bus_errors","queued_blocks"))
                if last_status["mode"]==0 and last_status["queued_blocks"]==0:
                    # Require two genuinely different device status refreshes,
                    # not repeated reads of one cached characteristic value.
                    if (signature==previous_signature and
                            previous_uptime is not None and
                            last_status["uptime_ms"] != previous_uptime):
                        final_status=last_status
                        break
                    previous_signature=signature
                    previous_uptime=last_status["uptime_ms"]
                else:
                    previous_signature=None
                    previous_uptime=None
                await asyncio.sleep(0.3)
            print("AFTER",final_status if final_status else
                  f"UNSETTLED last_status={last_status}")
            # Optional additive diagnostic characteristic on hardened v3
            # firmware; absence is normal when capturing older v3 devices.
            diag_char=client.services.get_characteristic(DIAGNOSTICS)
            if diag_char is None:
                print("DIAGNOSTICS absent (legacy v3)")
            else:
                try:
                    values=DIAG.unpack(bytes(await client.read_gatt_char(diag_char)))
                    keys=("version","mode","reserved","retry_attempts",
                          "skipped_packets","skipped_bytes","async_tx_errors",
                          "last_failed_seq","last_failed_uptime_ms","terminal_failures")
                    diagnostic=dict(zip(keys,values))
                    print("DIAGNOSTICS",diagnostic)
                except Exception as e:
                    diagnostic_read_error=str(e)
                    print("WARNING advertised DIAGNOSTICS unreadable:",e)
            try:await client.stop_notify(DATA)
            except Exception as e:print("WARNING unsubscribe:",e)

    secs=time.monotonic()-start
    print(f"PACKETS={packets} BLE_GAPS={gaps} BAD={bad} "
          f"FIFO_BYTES_RECEIVED={bytes_rx} RATE_BYTES_PER_SEC={bytes_rx/secs:.1f}")
    print("FIFO_HEADERS",{"combined":decoder.counts.get(0x8c,0),
          "acc_only":decoder.counts.get(0x84,0),
          "gyro_only":decoder.counts.get(0x88,0),
          "sensor_time":decoder.counts.get(0x44,0),
          "skipped_frames":decoder.skipped,
          "malformed":decoder.malformed})
    print("SENSOR_TIME_ANCHORS",anchor_tracker.summary())
    print("FILES",bin_path,csv_path,index_path,anchors_path)
    integrity_errors=integrity_failures(packets,bytes_rx,gaps,bad,
         decoder,anchor_tracker,final_status)
    qualification_errors=diagnostic_qualification_failures(
         diagnostic,diagnostic_read_error)
    # Explicitly distinguish incomplete data from complete data that
    # experienced recovered congestion. A strict qualification still fails.
    summary={"integrity":"FAIL" if integrity_errors else "PASS",
             "transport_qualification":"FAIL" if qualification_errors else "PASS",
             "integrity_failures":integrity_errors,
             "qualification_failures":qualification_errors,
             "protocol":protocol,"packets_received":packets,
             "fifo_bytes_received":bytes_rx,"ble_gaps":gaps,
             "bad_notifications":bad,"device_status":final_status,
             "device_diagnostics":diagnostic}
    result_path=a.prefix.with_suffix(".result.json")
    result_path.write_text(json.dumps(summary,indent=2)+"\n")
    print("INTEGRITY",summary["integrity"],integrity_errors)
    print("TRANSPORT_QUALIFICATION",summary["transport_qualification"],
          qualification_errors)
    print("RESULT",result_path)
    if integrity_errors or qualification_errors:
        raise SystemExit(2)  # Keep all original output files for diagnosis.

if __name__=="__main__":
    asyncio.run(main())