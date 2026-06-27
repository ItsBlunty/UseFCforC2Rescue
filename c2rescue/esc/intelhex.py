"""Minimal, strict Intel HEX parser.

Bluejay release hex files are plain Intel HEX. We support the record types that
appear in 8-bit EFM8 images:
    00 DATA, 01 EOF, 02 Extended Segment Address, 04 Extended Linear Address,
    03/05 (start address) are accepted and ignored.

Returns a SparseMemory (address -> byte) so the image assembler can pad/flatten.
"""
from __future__ import annotations


class HexError(ValueError):
    pass


class SparseMemory:
    def __init__(self) -> None:
        self._mem: dict[int, int] = {}

    def __setitem__(self, addr: int, value: int) -> None:
        self._mem[addr] = value & 0xFF

    def __getitem__(self, addr: int) -> int:
        return self._mem[addr]

    def __contains__(self, addr: int) -> bool:
        return addr in self._mem

    def __len__(self) -> int:
        return len(self._mem)

    @property
    def min_addr(self) -> int:
        return min(self._mem) if self._mem else 0

    @property
    def max_addr(self) -> int:
        return max(self._mem) if self._mem else 0

    def items(self):
        return self._mem.items()

    def to_padded(self, start: int, end: int, fill: int = 0xFF) -> bytearray:
        """Flatten [start, end) into a bytearray, filling gaps with `fill`."""
        out = bytearray([fill]) * (end - start)
        for addr, val in self._mem.items():
            if start <= addr < end:
                out[addr - start] = val
        return out


def _checksum_ok(raw: bytes) -> bool:
    return (sum(raw) & 0xFF) == 0


def parse_hex(text: str) -> SparseMemory:
    mem = SparseMemory()
    base = 0  # upper address bits from type 02/04
    saw_eof = False

    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if not line.startswith(":"):
            raise HexError(f"line {lineno}: record does not start with ':'")
        try:
            raw = bytes.fromhex(line[1:])
        except ValueError as e:
            raise HexError(f"line {lineno}: bad hex ({e})")
        if len(raw) < 5:
            raise HexError(f"line {lineno}: record too short")
        count = raw[0]
        if len(raw) != count + 5:
            raise HexError(f"line {lineno}: length mismatch "
                           f"(byte count {count}, have {len(raw) - 5} data)")
        if not _checksum_ok(raw):
            raise HexError(f"line {lineno}: checksum failure")

        addr = (raw[1] << 8) | raw[2]
        rectype = raw[3]
        data = raw[4:-1]

        if rectype == 0x00:                       # DATA
            for i, b in enumerate(data):
                mem[base + addr + i] = b
        elif rectype == 0x01:                     # EOF
            saw_eof = True
            break
        elif rectype == 0x02:                     # Extended Segment Address
            base = ((data[0] << 8) | data[1]) << 4
        elif rectype == 0x04:                     # Extended Linear Address
            base = ((data[0] << 8) | data[1]) << 16
        elif rectype in (0x03, 0x05):             # start address - ignore
            continue
        else:
            raise HexError(f"line {lineno}: unsupported record type {rectype:#04x}")

    if not saw_eof:
        raise HexError("missing EOF (:00000001FF) record")
    return mem
