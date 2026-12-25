"""Exercise the Air 2 Pro control queues and HID endpoints in Thumb emulation."""

import struct
import zlib

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from xreal import mcu_flash
from xreal.air2 import build_beam_cover_handoff, build_hub_video_retry as retry
from xreal.air2.tests.test_audio import FIRMWARE, USB_ENABLED, ThumbTestCase, needs_stock
from xreal.air2.tests.test_hub_video_retry import STATE

EP6_BUSY = 0x20000C85
CONFIG = 0x20000334
SETUP = 0x20000310
EP6_LEN = 0x400C0564
EP6_DATA = 0x400C0100 + 0x1B8
EP7_DATA = 0x400C0100 + 0x1F8


@needs_stock
class ControlTests(ThumbTestCase):
    @classmethod
    def setUpClass(cls):
        parent, _ = build_beam_cover_handoff.build_pair(
            mcu_flash.AIR2_PRO.stock.read_bytes(), (FIRMWARE / "1140").read_bytes())
        cls.image = retry.build(parent)

    def setUp(self):
        super().setUp()
        self.cpu.mem_map(0xE000E000, 0x1000)  # NVIC
        self.cpu.mem_map(0x40050000, 0x2000)  # dispatch and timestamp timers
        self.word(0x40050008, 1)
        # Stand in for the USB descriptor pointers and CRC table in initialized RAM.
        self.word(0x200001E8, 0x2000F000)
        self.word(0x2000F00C, 0x2000F020)
        self.cpu.mem_write(0x2000F020, b"\x12")
        for i in range(256):
            self.word(0x20000710 + i * 4, zlib.crc32(bytes([i]), 0xFFFFFFFF) ^ 0xFFFFFFFF)
        for addr in (0x13B2C, 0x2998, 0x21B0, 0x12748, 0x8130, 0x8114, 0x16A3A, 0x118EC):
            self.stubs[addr] = lambda: 0
        self.stubs[0x568] = self.format_version

    def word(self, address, value):
        self.cpu.mem_write(address, struct.pack("<I", value))

    def format_version(self):
        # The runtime formatter uses absolute flash addresses.
        dst, fmt, src = (self.cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        self.assertEqual(self.cpu.mem_read(fmt, 3), b"%s\x00")
        version = bytes(self.cpu.mem_read(src, 32)).split(b"\0")[0]
        self.cpu.mem_write(dst, version + b"\0")
        return len(version)

    def start(self):
        self.run_code(0x1161A, 0x1161E)  # initialize HVR, cover and trace reports
        self.run_code(0x92CC)  # initialize the four stock queues

    def tick(self):
        self.run_code(0x11A40, count=15000)

    def notify_switch(self):
        # Brightness + queues op 0x6c05 before USB initialization at 0x186d6.
        self.run_code(0x18688, 0x18692, count=5000)
        self.tick()
        self.assertEqual(self.cpu.mem_read(0x2000DC94, 2), bytes(2))

    def configure(self, value=1):
        self.cpu.mem_write(SETUP, bytes([0, 9, value, 0, 0, 0, 0, 0]))
        self.run_code(0x12AEC, 0x12CBA)
        self.assertEqual(self.byte(CONFIG), value)

    def attach(self):
        self.run_code(0x12648)
        self.assertEqual(self.byte(USB_ENABLED), 1)
        self.run_code(0x12508, 0x1250C)  # bus reset
        self.word(EP6_LEN, 0)  # hardware discards any pending IN transfer
        self.configure()

    def request(self, op, payload=b""):
        self.cpu.mem_write(EP7_DATA, mcu_flash.cmd_build(op, payload))
        self.run_code(0x62CC, count=5000)  # host OUT interrupt
        self.tick()  # parse, dispatch, build the response and service control IN

    def reply(self, op):
        self.assertEqual(self.byte(EP6_LEN), 64)
        self.assertEqual(self.byte(EP6_BUSY), 1)
        frame = bytes(self.cpu.mem_read(EP6_DATA, 64))
        length = int.from_bytes(frame[5:7], "little")
        self.assertEqual(zlib.crc32(frame[5:5 + length]), int.from_bytes(frame[1:5], "little"))
        response = mcu_flash.parse_rsp(frame[:5 + length])
        self.assertEqual((response["msgid"], response["status"]), (op, 0))
        self.word(EP6_LEN, 0)
        self.run_code(0x62C0)  # successful IN completion
        self.assertEqual(self.byte(EP6_BUSY), 0)
        return response["payload"]

    def check_replies(self):
        self.request(38)
        self.assertEqual(self.reply(38), mcu_flash.AIR2_PRO.version.encode())
        self.request(43, b"\xa7\xad\x07")
        self.assertEqual(self.reply(43), b"HVR3" + bytes(8) + b"\x01")

    def test_hvr3_drops_early_events_then_answers_control(self):
        self.start()
        for _ in range(32):  # more than one 1 KiB queue of switch events
            self.notify_switch()
        self.assertEqual(self.byte(EP6_BUSY), 0)
        self.assertEqual(self.byte(EP6_LEN), 0)
        self.run_code(0x12648)
        self.notify_switch()  # USB enabled, no SET_CONFIGURATION yet
        self.assertEqual(self.byte(EP6_BUSY), 0)
        self.assertEqual(self.byte(EP6_LEN), 0)
        self.configure()
        self.check_replies()

    def test_reconnect_image_answers_after_early_events_and_usb_restart(self):
        self.start()
        for _ in range(2):
            self.notify_switch()
            self.assertEqual(self.byte(EP6_BUSY), 0)
            self.attach()
            self.request(38)
            self.assertEqual(self.reply(38), mcu_flash.AIR2_PRO.version.encode())
            for page, marker in ((7, b"HVR3" + bytes(8) + b"\x01"), (0, b"ATR4"), (5, b"BHD1")):
                self.request(43, bytes([0xA7, 0xAD, page]))
                self.assertEqual(self.reply(43)[:len(marker)], marker)
            self.request(38)  # disconnect before the IN-completion interrupt
            self.run_code(0x1866A, 0x18670)
            self.assertEqual(self.byte(USB_ENABLED), 0)
            self.assertEqual(self.byte(EP6_BUSY), 0)

    def test_hvr3_waits_for_configuration_and_keeps_hub_result(self):
        self.start()
        result = bytes([5, 3, 2, 1, 2, 4, 1, 0])
        self.cpu.mem_write(STATE + 8, result)
        self.attach()
        self.configure(0)
        self.notify_switch()
        self.assertEqual(self.byte(EP6_BUSY), 0)
        self.configure()
        for page, expected in ((7, b"HVR3" + result + b"\x01"), (5, b"BHD1" + bytes(5)), (0, b"ATR4")):
            self.request(43, bytes([0xA7, 0xAD, page]))
            self.assertEqual(self.reply(43)[:len(expected)], expected)

    def test_hvr3_in_flight_reply_survives_timer_ticks(self):
        self.start()
        self.attach()
        self.request(38)
        self.tick()
        self.notify_switch()
        self.assertEqual(self.reply(38), mcu_flash.AIR2_PRO.version.encode())
        self.check_replies()

    def test_hvr3_clears_abandoned_transfer_on_reset_or_detach(self):
        self.start()
        self.attach()
        for reset in (True, False):
            self.request(38)
            self.assertEqual(self.byte(EP6_BUSY), 1)
            self.cpu.mem_write(EP6_BUSY - 1, b"\x01\x01\x01")
            if reset:
                self.word(0x400C0008, 7)
                self.run_code(0x12508, 0x1250C)
                self.assertEqual(self.byte(0x400C0008), 0)
            else:
                self.run_code(0x1866A, 0x18670)
            self.assertEqual(self.byte(USB_ENABLED), int(reset))
            self.assertEqual(self.byte(CONFIG), 0)
            self.assertEqual(self.cpu.mem_read(EP6_BUSY - 1, 3), b"\x01\x00\x01")
            self.word(EP6_LEN, 0)
            self.notify_switch()
            self.assertEqual(self.byte(EP6_BUSY), 0)
            if not reset:
                self.run_code(0x12648)
            self.configure()
            self.check_replies()
