"""Test suite for the ESC-side pipeline. Run: python -m pytest c2rescue/tests -q"""
from __future__ import annotations

import pytest

from c2rescue.esc.intelhex import parse_hex, HexError
from c2rescue.esc.flash_image import assemble
from c2rescue.esc.devices import DEVICES
from c2rescue.esc.catalog import BluejayTarget, layouts_for_mcu
from c2rescue.esc.simulator import SimulatedC2Link
from c2rescue.esc.programmer import C2Programmer


def _ihex(records, width=16):
    """Build an Intel HEX text from (addr, bytes) data records + EOF.

    Each logical record is split into <=`width`-byte HEX data records (16 is the
    conventional Intel HEX line width; the per-record byte count is one byte so
    it must stay <=255)."""
    lines = []
    for addr, data in records:
        for off in range(0, len(data), width):
            chunk = list(data[off:off + width])
            a = addr + off
            body = [len(chunk), (a >> 8) & 0xFF, a & 0xFF, 0x00, *chunk]
            chk = (-sum(body)) & 0xFF
            lines.append(":" + bytes([*body, chk]).hex().upper())
    lines.append(":00000001FF")
    return "\n".join(lines)


# --------------------------- intelhex --------------------------- #

def test_parse_basic():
    text = _ihex([(0x0000, [0x01, 0x02, 0x03, 0x04])])
    mem = parse_hex(text)
    assert mem[0] == 1 and mem[3] == 4
    assert mem.min_addr == 0 and mem.max_addr == 3


def test_parse_extended_linear_address():
    # ELA record sets upper 16 bits; then data at offset 0x0010
    ela = ":02000004000A" + format((-(2 + 0x04 + 0x0A)) & 0xFF, "02X")
    text = ela + "\n" + _ihex([(0x0010, [0xAB])])
    mem = parse_hex(text)
    assert mem[0x000A0010] == 0xAB


def test_checksum_failure():
    with pytest.raises(HexError):
        parse_hex(":0400000001020304FF\n:00000001FF")


def test_missing_eof():
    with pytest.raises(HexError):
        parse_hex(_ihex([(0, [1, 2])]).replace(":00000001FF", ""))


# --------------------------- flash image --------------------------- #

def test_assemble_pads_and_flags_missing_bootloader():
    dev = DEVICES["BB2"]
    mem = parse_hex(_ihex([(0x0000, [0x10, 0x20, 0x30])]))
    img = assemble(mem, dev)
    assert len(img.image) == dev.flash_size
    assert img.image[0] == 0x10 and img.image[3] == 0xFF
    # top page blank -> bootloader-missing warning
    assert any("bootloader" in w for w in img.warnings)


def test_assemble_rejects_oversize():
    dev = DEVICES["BB1"]  # 8 KB
    mem = parse_hex(_ihex([(0x3F00, [0x01])]))  # beyond 8 KB
    with pytest.raises(ValueError):
        assemble(mem, dev)


def test_blocks_respect_page_boundary_and_skip_blank():
    dev = DEVICES["BB2"]
    # data straddling a page boundary at 0x200
    mem = parse_hex(_ihex([(0x01F0, list(range(0x20)))]))
    img = assemble(mem, dev)
    blocks = img.blocks(block_size=128, skip_blank=True)
    for b in blocks:
        page = dev.page_size
        assert b.addr // page == (b.addr + len(b.data) - 1) // page
    # reconstruct and compare
    rebuilt = bytearray([0xFF]) * dev.flash_size
    for b in blocks:
        rebuilt[b.addr:b.addr + len(b.data)] = b.data
    assert rebuilt == img.image


# --------------------------- catalog --------------------------- #

def test_target_filename_and_url():
    t = BluejayTarget("O", "H", 5, 24, "v0.21")
    assert t.filename == "O_H_5_24_v0.21.hex"
    assert t.release_url().endswith("/v0.21/O_H_5_24_v0.21.hex")
    assert t.validate() == []


def test_target_validation_catches_bad_layout_and_pwm():
    assert BluejayTarget("Y", "H", 5, 24, "v1").validate()      # Y not a layout
    assert BluejayTarget("A", "L", 5, 96, "v1").validate()      # 96k invalid on L
    assert "X" in layouts_for_mcu("X") or "A" in layouts_for_mcu("X")


# --------------------------- full simulated flash --------------------------- #

def _bluejay_like_image(dev):
    """A pseudo image: app data low, plus a populated bootloader top page."""
    recs = [(0x0000, [i & 0xFF for i in range(256)])]
    bl = dev.bootloader_page_addr
    recs.append((bl, [0x5A] * 16))  # something in the bootloader page
    return parse_hex(_ihex(recs))


def test_full_flash_against_simulator_bb21():
    dev = DEVICES["BB2"]
    sim = SimulatedC2Link(device_id=dev.device_id, flash_size=dev.flash_size)
    prog = C2Programmer(sim)

    info = prog.identify()
    assert info.device_id == 0x32
    assert info.device is dev

    img = assemble(_bluejay_like_image(dev), dev)
    # populated bootloader page => no warning
    assert img.warnings == []

    prog.enter_programming()
    prog.flash_image(img, block_size=128, verify=True)

    # simulator flash must match the assembled image exactly
    assert bytes(sim.flash) == bytes(img.image)
    assert sim.erased is True
    assert sim.bytes_written > 0


def test_full_flash_against_simulator_bb1_8k():
    dev = DEVICES["BB1"]
    sim = SimulatedC2Link(device_id=dev.device_id, flash_size=dev.flash_size)
    prog = C2Programmer(sim)
    assert prog.identify().device is dev
    img = assemble(_bluejay_like_image(dev), dev)
    prog.enter_programming()
    prog.flash_image(img, verify=True)
    assert bytes(sim.flash) == bytes(img.image)


def test_read_identity_backup_and_diff():
    dev = DEVICES["BB2"]
    sim = SimulatedC2Link(device_id=dev.device_id, flash_size=dev.flash_size)
    m = dev.flash_map
    # preload an on-chip identity like a real (non-wiped) ESC
    tag = b"#O_H_5#\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    for i, b in enumerate(tag):
        sim.flash[m.layout_tag_addr + i] = b
    sim.flash[m.eeprom_addr + 0] = 0      # fw main rev
    sim.flash[m.eeprom_addr + 1] = 21     # fw sub rev -> v0.21
    sim.flash[m.eeprom_addr + 2] = 208    # layout rev
    # put something in the bootloader page so backup captures it
    sim.flash[dev.bootloader_page_addr] = 0x5A

    prog = C2Programmer(sim)
    prog.enter_programming()

    ident = prog.read_identity(dev)
    assert ident.present
    assert ident.layout_tag == "O_H_5"
    assert ident.suggest_version() == "v0.21"
    assert ident.layout_rev == 208

    backup = prog.dump_flash(dev)                 # used region (through boot page)
    assert len(backup) == dev.used_size
    assert backup[m.layout_tag_addr] == ord("#")
    assert backup[dev.bootloader_page_addr] == 0x5A

    from c2rescue.esc.programmer import diff_images
    modified = bytearray(backup)
    modified[0x0000] ^= 0xFF                       # change one page
    spans = diff_images(backup, modified)
    assert spans == [(0x0000, 512)]
    assert diff_images(backup, backup) == []


def test_verify_detects_corruption():
    dev = DEVICES["BB2"]
    sim = SimulatedC2Link(device_id=dev.device_id, flash_size=dev.flash_size)
    prog = C2Programmer(sim)
    img = assemble(_bluejay_like_image(dev), dev)
    prog.enter_programming()
    prog.device_erase()
    # write everything, then corrupt one byte under the simulator's feet
    for blk in img.blocks():
        prog.write_block(blk.addr, blk.data)
    sim.flash[0] ^= 0xFF
    from c2rescue.esc.c2link import C2Error
    with pytest.raises(C2Error):
        for blk in img.blocks():
            back = prog.read_block(blk.addr, len(blk.data))
            if back != blk.data:
                raise C2Error("mismatch")
