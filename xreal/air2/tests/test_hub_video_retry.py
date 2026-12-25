"""Run the patched Thumb instructions with the timer and I2C bus simulated."""

import struct
from pathlib import Path

from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_SP,
)

from xreal import mcu_flash
from xreal.air2 import build_beam_cover_handoff, build_hub_video_retry as retry, build_mcu, hub_video_status
from xreal.air2.tests.test_audio import (
    ADDRESS, BRIDGE_STATE, FIRMWARE, SESSION, STOCK_AVAILABLE, USB_ENABLED, ThumbTestCase, needs_stock,
)

STATE = 0x2001C4F0
REGS = (0x86, 0x88, 0x89, 0x90, 0xB8, 0xB6)
HDMI_LATCH = 0x2000123A


class RetryTests(ThumbTestCase):
    @classmethod
    def setUpClass(cls):
        if STOCK_AVAILABLE:
            cls.parent, _ = build_beam_cover_handoff.build_pair(
                mcu_flash.AIR2_PRO.stock.read_bytes(), (FIRMWARE / "1140").read_bytes())
            cls.image = retry.build(cls.parent)
            return
        # CI runs the published Thumb helpers with no vendor image. Stub calls
        # to the policy, cover initializer and stock B6 setter below.
        rom = bytearray(build_mcu.SIZE)
        for addr, code in ((build_mcu.HOTPLUG_ACTION_OFFSET, build_mcu.HOTPLUG_ACTION),
                           (build_mcu.AUDIO_TIMED_TRACE_READ, build_mcu.AUDIO_TIMED_TRACE_READ_HELPER)):
            rom[addr:addr + len(code)] = code
        for addr, _, after in retry.HOOKS + retry.DP_STARTUP + retry.USB_CONTROL + retry.RECONNECT:
            code = bytes.fromhex(after)
            rom[addr:addr + len(code)] = code
        cls.image = bytes(rom)

    def setUp(self):
        super().setUp()
        self.cpu.mem_map(0x40004000, 0x1000)
        self.cpu.mem_map(0x40048000, 0x1000)

        if not STOCK_AVAILABLE:
            self.stubs.update({0x3140: lambda: 0, 0x1E4B8: lambda: 0, 0x5274: self.set_b6})

    def set_b6(self):
        value = self.cpu.reg_read(UC_ARM_REG_R0)
        self.cpu.mem_write(BRIDGE_STATE + 7, bytes([value]))
        self.writes.append(value)
        return 0

    def initialize(self, b6, now):
        self.cpu.mem_write(STATE, b"\xff" * 16)
        self.cpu.mem_write(ADDRESS, bytes(4))
        self.cpu.mem_write(USB_ENABLED, b"\0")
        self.cpu.mem_write(HDMI_LATCH, b"\0")
        self.cpu.mem_write(BRIDGE_STATE, bytes(8))
        self.cpu.mem_write(SESSION, bytes(3))
        self.calls.clear()
        self.ticks = now
        self.failed = None
        self.values = dict(zip(REGS, (2, 1, 2, 4, 1, b6)))
        self.writes = []
        self.reads = []
        self.stubs.update({
            0x13B2C: lambda: 0, 0x16A3A: lambda: 0, 0x112C8: lambda: 0,
            0x7C4C: lambda: self.ticks, 0x59E0: self.write, 0x7D14: self.read,
        })
        self.run_code(0x1161A, 0x1161E)
        self.assertEqual(self.cpu.mem_read(STATE, 32), bytes(32))

    def start(self, b6=0):
        self.initialize(b6, 0)
        if STOCK_AVAILABLE:
            self.cold_dp(b6)
            for _ in range(165):
                self.poll(0)
            self.assertEqual(self.byte(SESSION), 165)
            self.assertEqual(self.byte(STATE + 8), 0)
            self.poll(0)
        else:
            # Enter the same arm helper reached once the startup wait expires.
            self.cpu.mem_write(SESSION, b"\xa7")
            self.cpu.mem_write(BRIDGE_STATE + 2, b"\x01")
            self.cpu.mem_write(BRIDGE_STATE + 7, bytes([b6]))
            self.run_code(0x1E4DE)
        self.assertEqual(self.byte(SESSION), 0xA7)
        self.assertEqual(self.byte(STATE + 8), 1)
        self.assertEqual(self.writes, [])

    def cold_dp(self, b6):
        # Execute the bridge selector and the startup sequence through amplifier
        # init. Leave the stock pin switch and I2S clock operations executable.
        for addr in (0x5088, 0x592C, 0x5A4C, 0x5A70, 0x6E72, 0x10CB8, 0xD39C, 0xE4F8,
                     0x9260, 0x103DC, 0xFE08, 0xFDDC, 0xEAF8, 0x11208):
            self.stubs[addr] = lambda: 0
        for addr in (0x1EA4, 0x8618, 0x12648, 0x12288):
            self.stubs[addr] = lambda: self.fail("unexpected USB setup or wait")
        self.cpu.mem_write(0x20000D6C, b"\x07")
        self.cpu.mem_write(0x20000D4C + 2 * 7, struct.pack("<H", 0x180))
        self.cpu.mem_write(0x20000E52, struct.pack("<H", 0x2C7))
        self.cpu.mem_write(BRIDGE_STATE + 7, bytes([b6]))
        sp = self.cpu.reg_read(UC_ARM_REG_SP)
        self.run_code(0x50EC, 0x50FE)
        self.cpu.reg_write(UC_ARM_REG_SP, sp)
        self.run_code(0x116AC, 0x116E8)
        self.assertEqual(self.byte(BRIDGE_STATE + 2), 1)
        self.assertEqual(self.byte(0x200003C2), 2)  # DP pins
        self.assertEqual(self.byte(USB_ENABLED), 0)
        self.assertEqual(self.cpu.mem_read(0x20000E52, 2), struct.pack("<H", 0x180))
        self.stubs[0x1133C] = self.stubs[0x9518] = lambda: 1
        self.run_code(0x1C30)
        self.assertIn((0x1133C, 0x180), self.calls)

    def write(self):
        reg = self.cpu.reg_read(UC_ARM_REG_R0)
        value = self.cpu.reg_read(UC_ARM_REG_R1)
        if reg == 0xFF:
            self.assertEqual(value, 0xE0)
            return int(self.failed == "page")
        if reg == 0xB8:
            self.assertEqual(value, 1)
            return 0
        self.assertEqual(reg, 0xB6)
        self.writes.append(value)
        return int(self.failed == "write")

    def read(self):
        reg = self.cpu.reg_read(UC_ARM_REG_R2)
        self.reads.append(reg)
        self.assertEqual(self.cpu.reg_read(UC_ARM_REG_R0), 0x40081000)
        self.assertEqual(self.cpu.reg_read(UC_ARM_REG_R1), 0x43)
        self.assertEqual(self.cpu.reg_read(UC_ARM_REG_R3), 1)
        sp = self.cpu.reg_read(UC_ARM_REG_SP)
        self.assertEqual(sp % 8, 0)
        out, size, timeout = struct.unpack("<III", self.cpu.mem_read(sp, 12))
        self.assertEqual((size, timeout), (1, 50))
        if reg == self.failed:
            return 1
        self.cpu.mem_write(out, bytes([self.values[reg]]))
        return 0

    def poll(self, *times):
        for at in times:
            self.ticks = at & 0xFFFFFFFF
            sp = self.cpu.reg_read(UC_ARM_REG_SP)
            self.run_code(0x1E016, 0x1E01A)
            self.assertEqual(self.cpu.reg_read(UC_ARM_REG_SP), sp)

    def report(self, page=7):
        packet, length = 0x20001800, 0x20001880
        self.cpu.mem_write(packet, bytes([0xA7, 0xAD, page]) + bytes(40))
        self.cpu.reg_write(UC_ARM_REG_R0, packet)
        self.cpu.reg_write(UC_ARM_REG_R1, length)
        self.cpu.reg_write(UC_ARM_REG_R4, 0x2B)
        self.run_code(0x1DFC0)
        return bytes(self.cpu.mem_read(packet, self.byte(length)))

    def test_reject_wrong_parent(self):
        with self.assertRaisesRegex(SystemExit, "exact bidirectional"):
            retry.build(bytes(build_mcu.SIZE))

    @needs_stock
    def test_only_guarded_ranges_and_crc_change(self):
        expected = bytearray(self.parent)
        for addr, before, after in retry.HOOKS + retry.DP_STARTUP + retry.USB_CONTROL + retry.RECONNECT:
            size = len(bytes.fromhex(before))
            self.assertEqual(expected[addr:addr + size], bytes.fromhex(before))
            expected[addr:addr + size] = bytes.fromhex(after)
        self.assertEqual(self.image[4:], expected[4:])
        info = mcu_flash.check_image(self.image)
        self.assertEqual(info.models, {"air2pro"})
        self.assertEqual(info.sha256.upper(), retry.RECONNECT_SHA256)

    def test_assembly_matches_offline_builder(self):
        try:
            import keystone
        except ImportError:
            self.skipTest("optional assembler is unavailable")
        assembler = keystone.Ks(keystone.KS_ARCH_ARM, keystone.KS_MODE_THUMB)
        for name, patches in (("dp_startup.s", retry.DP_STARTUP), ("hvr3_usb_control.s", retry.USB_CONTROL),
                              ("hvr3_reconnect.s", retry.RECONNECT)):
            src = Path(retry.__file__).with_name(name).read_text(encoding="ascii")
            blocks = {}
            for block in src.split("@ offset ")[1:]:
                origin, _, body = block.partition("\n")
                code = "\n".join(line.partition("@")[0] for line in body.splitlines())
                addr = int(origin, 16)
                blocks[addr] = bytes(assembler.asm(code, addr)[0])
            self.assertEqual(blocks, {addr: bytes.fromhex(code) for addr, _, code in patches})

    def working_link(self, at=4000):
        self.values.update({0x86: 0, 0x88: 5, 0x89: 0, 0x90: 11})
        self.poll(at)
        self.assertEqual(self.report()[4:6], bytes([7, 0]))

    def stall(self, state=3):
        self.values.update({0x86: 0, 0x88: state, 0x89: 2, 0x90: 4})

    def test_reconnect_late_stall_and_next_outage(self):
        self.start(1)
        self.working_link()
        self.reads.clear()
        self.poll(4001, 7999, 8000, 12000)
        self.assertEqual(self.reads, [0x86, 0x88] * 2)
        for at, b6 in ((80000, 1), (160000, 0)):
            self.stall()
            self.writes.clear()
            self.poll(at, at + 3999, at + 4000, at + 7999)
            self.assertEqual(self.report()[5], 2)
            self.assertEqual(self.writes, [])
            self.poll(at + 8000)
            self.assertEqual(self.report(), b"HVR3" + bytes([5, 3, 0, 3, 2, 4, 1, b6, 1]))
            self.assertIn("HVR3 reconnect", hub_video_status.describe(self.report()))
            self.values[0xB6] = 1 - b6
            self.poll(at + 12000, at + 16000, at + 24000, at + 40000)
            self.assertEqual(self.writes, [1 - b6])
            self.working_link(at + 44000)

    def test_reconnect_coexists_with_powered_hdmi_handler(self):
        self.start()
        self.working_link()
        # Execute the existing HDMI disconnect edge. Leave its latch set
        # across a long loss, then simulate the source attempting to train.
        self.values.update({0x86: 2, 0x88: 1, 0x89: 2, 0x90: 4})
        self.stubs[0x52F6] = lambda: self.values[0x86]
        self.stubs[0x5244] = lambda: self.values[self.cpu.reg_read(UC_ARM_REG_R0)]
        self.run_code(0x1DCC0)
        self.assertEqual(self.byte(HDMI_LATCH), 1)
        self.assertEqual(self.writes, [1])
        self.values[0xB6] = 1
        self.poll(*range(8000, 88000, 4000))
        self.assertEqual(self.writes, [1])
        self.values[0x88] = 3
        self.run_code(0x1DCC0)
        self.poll(88000, 92000)
        self.assertEqual(self.writes, [1])
        self.poll(96000, 100000, 104000, 108000)
        self.assertEqual(self.writes, [1, 0])

    def test_reconnect_reserves_the_retry_while_beam_is_disconnected(self):
        self.start(1)
        self.working_link()
        self.stall(1)
        self.poll(*range(8000, 48000, 4000))  # source unplugged for ten seconds
        self.assertEqual(self.writes, [])
        self.assertEqual(self.report()[4:6], bytes([7, 0]))
        self.stall(3)
        self.poll(48000, 52000)
        self.assertEqual(self.writes, [])
        self.poll(56000, 60000, 64000, 68000, 90000)
        self.assertEqual(self.writes, [0])

    def test_reconnect_requires_fresh_samples_after_transition_or_error(self):
        self.start()
        self.working_link()
        self.stall(3)
        self.poll(8000, 12000)
        self.assertEqual(self.report()[5], 2)
        self.values[0x86] = 2
        self.poll(16000)
        self.assertEqual(self.report()[5], 1)
        self.failed = 0x89
        self.poll(20000)
        self.assertEqual(self.report()[5], 0)
        self.failed = None
        self.poll(24000, 28000)
        self.working_link(32000)
        self.stall()
        self.poll(36000, 40000, 60000)  # expired six-second window
        self.assertEqual(self.writes, [])
        self.poll(64000, 68000, 72000)
        self.assertEqual(self.writes, [1])

    def test_reconnect_cancels_on_usb_or_mode_change_during_last_read(self):
        for addr, val in ((USB_ENABLED, 1), (ADDRESS, 7), (SESSION, 0xA9),
                          (BRIDGE_STATE + 2, 0), (BRIDGE_STATE + 3, 1), (BRIDGE_STATE + 7, 1)):
            with self.subTest(addr=hex(addr)):
                self.start()
                self.working_link()
                self.stall()
                self.poll(8000, 12000)

                def switch_during_read():
                    if self.cpu.reg_read(UC_ARM_REG_R2) == 0xB6:
                        self.cpu.mem_write(addr, bytes([val]))
                    return self.read()

                self.stubs[0x7D14] = switch_during_read
                self.poll(16000, 20000, 24000, 28000)
                self.assertEqual(self.writes, [])

    def test_reconnect_startup_and_latched_write_failure(self):
        self.start()
        self.poll(4000, 8000, 12000)
        self.assertEqual(self.writes, [1])
        self.values[0xB6] = 1
        self.working_link(0xFFFFE000)
        self.stall()
        self.failed = "write"
        self.poll(*(0xFFFFE000 + 4000 * n for n in range(1, 12)))
        self.assertEqual(self.writes, [1, 0])
        self.assertEqual(self.byte(BRIDGE_STATE + 7), 1)
        self.assertEqual(self.report()[4:6], bytes([6, 3]))

    def test_reconnect_ignores_ambiguous_links_and_wrong_audio_route(self):
        self.start()
        self.working_link()
        for at, (reg, value) in enumerate(((0x86, 1), (0x88, 2), (0x89, 0), (0x90, 11),
                                           (0xB8, 0), (0xB6, 1)), start=1):
            self.stall()
            self.values.update({0xB8: 1, 0xB6: 0})
            self.values[reg] = value
            self.poll(*(at * 20000 + i * 4000 for i in range(4)))
        self.assertEqual(self.writes, [])

    @needs_stock
    def test_dp_startup_requires_continuous_wait_and_live_dp(self):
        self.initialize(0, 0)
        self.cold_dp(0)
        self.cpu.mem_write(SESSION, b"\xa5")
        self.status = 0
        self.poll(0)
        self.assertEqual(self.byte(SESSION), 0)
        self.status = 0xA3
        for address, live in ((7, 1), (0, 0), (0, 2)):
            self.cpu.mem_write(SESSION, b"\xa5")
            self.cpu.mem_write(ADDRESS, bytes([address]))
            self.stubs[0x47A6] = lambda: live
            self.poll(0, 4000, 8000, 12000)
            self.assertEqual(self.byte(SESSION), 0xA9)
            self.assertEqual(self.report(), b"HVR3" + bytes(8) + b"\x01")
            self.assertEqual(self.reads, [])
            self.assertEqual(self.writes, [])

    def test_usb_padding_after_revision(self):
        self.start()
        self.assertIn("HVR3 reconnect v1", hub_video_status.describe(self.report() + bytes(32)))

    def test_reject_invalid_status_reports(self):
        for data in (b"", b"ATR4" + bytes(8) + b"\x01", b"HVR3" + bytes(8),
                     b"HVR3" + bytes([8]) + bytes(7) + b"\x01", b"HVR3" + bytes(9),
                     b"HVR3" + bytes([1, 4]) + bytes(6) + b"\x01"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                hub_video_status.describe(data)
