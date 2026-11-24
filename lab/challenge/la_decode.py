"""Decode the FaultyCat LA capture for the UART/SPI challenge.

The LA returns one byte per sample; bit N is scanner CH N (GP N).
- UART: 9600 8N1, CH0 = master TX, CH1 = target TX.
- SPI: mode 0, CH2=CS, CH3=SCK, CH4=MOSI, CH5=MISO.
"""
from __future__ import annotations

from typing import Iterable


def _bits(samples: bytes, channel: int) -> list[int]:
    return [(b >> channel) & 1 for b in samples]


def decode_uart(samples: bytes, interval_us: int, channel: int, baud: int = 9600):
    bits = _bits(samples, channel)
    bit_samples = (1_000_000.0 / baud) / float(interval_us)
    out: list[int] = []
    starts: list[int] = []
    n = len(bits)
    i = 0
    while i < n - 1:
        # falling edge = start bit
        if bits[i] == 1 and bits[i + 1] == 0:
            start = i + 1
            value = 0
            ok = True
            for k in range(8):
                idx = int(round(start + (1.5 + k) * bit_samples))
                if idx >= n:
                    ok = False
                    break
                value |= (bits[idx] & 1) << k
            stop_idx = int(round(start + 9.5 * bit_samples))
            if ok and stop_idx < n and bits[stop_idx] == 1:
                out.append(value)
                starts.append(start * interval_us)
                # Land just before the next start bit so the falling-edge
                # detector sees the stop->start transition.
                i = int(round(start + 9.5 * bit_samples))
                continue
        i += 1
    text = bytes(out).decode("utf-8", "replace").replace("\r", "").replace("\x00", "")
    return {"text": text.strip(), "bytes": out, "starts_us": starts}


def decode_spi(samples: bytes, interval_us: int,
               cs: int = 2, sck: int = 3, mosi: int = 4, miso: int = 5):
    c_bits = _bits(samples, cs)
    s_bits = _bits(samples, sck)
    mo_bits = _bits(samples, mosi)
    mi_bits = _bits(samples, miso)

    mos: list[int] = []
    mis: list[int] = []
    mo_byte = mi_byte = 0
    nbits = 0
    active = False
    prev_sck = 0

    for i in range(len(c_bits)):
        if c_bits[i] == 0:
            if not active:
                active = True
                prev_sck = s_bits[i]
            if prev_sck == 0 and s_bits[i] == 1:
                mo_byte = ((mo_byte << 1) | mo_bits[i]) & 0xFF
                mi_byte = ((mi_byte << 1) | mi_bits[i]) & 0xFF
                nbits += 1
                if nbits == 8:
                    mos.append(mo_byte)
                    mis.append(mi_byte)
                    mo_byte = mi_byte = 0
                    nbits = 0
            prev_sck = s_bits[i]
        else:
            active = False
            prev_sck = 0

    write = mos[:32]
    read = mis[32:64] if len(mis) >= 64 else mis[32:]

    def text_of(frame: list[int], marker: int) -> str:
        if len(frame) >= 2 and frame[0] == marker:
            n = min(frame[1], len(frame) - 2, 30)
            return bytes(frame[2 : 2 + n]).decode("utf-8", "replace").strip()
        return ""

    return {
        "write_bytes": write,
        "read_bytes": read,
        "write_text": text_of(write, 0xAA),
        "read_text": text_of(read, 0x55),
        "response": text_of(read, 0x55),
    }


def waveform(samples: bytes, interval_us: int,
             channels: Iterable[tuple[str, int]]) -> dict:
    out = []
    for name, ch in channels:
        edges: list[list[int]] = []
        last = None
        for i, b in enumerate(samples):
            v = (b >> ch) & 1
            if v != last:
                edges.append([i * interval_us, v])
                last = v
        out.append({"name": name, "channel": ch, "edges": edges})
    return {"interval_us": interval_us, "channels": out}
