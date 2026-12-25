"""Build HVR3 reconnect v1 from the Air 2 Pro bidirectional Beam MCU."""

import argparse
from pathlib import Path

from . import build_beam_cover_handoff as cover, build_mcu

RECONNECT_SHA256 = "B1738795007F553B1A5EACC916823B672BFDCAAC3436DC1EB77B9AA289B33738"

# Assembled from hvr3_reconnect.s. The builder only needs the standard library.
OBSERVER = bytes.fromhex(
    "66480021016041608160c160fff70cbf10b5f1f74dfb614c207a28b9e9f7cefa2060606001202072"
    "10bdf0b587b0e4f73ffd5a4c277a002f78d0594e5948fff7e5fa7cd1e9f7bafa6168411ab1f57a6f"
    "6cd36060ff20e021e7f77af9002870d152a50027012001903220029004a838444321017000900123"
    "4b48ea5de9f702fb00285ed1fff7c0fb50d00137062fedd3277a0498bdf81410f279012a4fd81202"
    "013291424bd120f002032c4a934242d0012f01d0072f39d123f40073284a934241d1830502d4fff7"
    "c7fe3cd1627a3ab1638985b2ab4202d1e3898b4204d00022012f01d063682360013262726081000c"
    "a081e181032a19d3e9f760fa2168401a45f6c05188421ad22648fff77ffa16d1e57bf079854212d1"
    "0520207285f001052946b620e7f714f910b9f57107b0f0bd06202072fae7072700222781d6e70320"
    "02e0042000e00220277a072f02d0012fecd107462781e9e7000000000005000b000102048278072a"
    "01d0fff7b1be10b50d220a800fa1042200f009f807490831082200f004f801220270002010bd11f8"
    "013b00f8013b013af9d17047f0c401207a030020480200200010084086888990b8b600bf48565233"
)

# Reserve 16 bytes immediately below the two cover states. Both stack tops
# remain eight-byte aligned. The original audio and handoff handlers still run.
HOOKS = (
    (0x00040, "00c50120", "f0c40120"),  # vector stack
    (0x002C8, "00c50120", "f0c40120"),  # runtime stack
    (0x1161A, "0cf04dff", "0df039f8"),  # initialize before cover state
    (0x0FD2E, "00f007f8", "0ef0b7fc"),  # chain the saved gain helper
    (0x1E016, "e5f793f8", "00f050fb"),  # poll on both display loops
)


# DP startup and USB control have matching Thumb sources in dp_startup.s
# and hvr3_usb_control.s.
DP_STARTUP = (
    (0x050F8, "0020", "0120"),                  # E0B8 = DP at bridge init
    (0x116AC, "f0f7fafb", "0cf00cff"),          # DP audio pins
    (0x116BC, "f6f7acff00f0c2ff", "00bf" * 4),  # no MCU I2S output or USB attach
    (0x116E0, "00f0d2fd", "0cf07eff"),          # saved gain instead of USB wait
    (0x01CF0, "40f2c720", "2548c088"),          # keep it on initial speaker open
    (0x1DC56, "01342c70", "e5f794ba"),          # cancel on USB address
    (0x1E61E, "04490978", "00f009b8"),          # + hold with USB disabled
    (0x03172, "30b90fe0012027490870a820287004e0", "012805d1a72028701bf0b0f938bd00bf"),
    (0x1E4C8, "00" * 32, "10b5e7f7bffa0548e3f76efee3f796fce7f7cafa10bd10b500f0e1b81d000077"),
    (0x1E5E0, "00" * 28, "03480449097830f811000349c88070474c0d00206c0d00204c0e0020"),
    (0x1E634, "00" * 28, "04490978044809b9012101700178fff7eebf00bf5b0200207c030020"),
)


USB_CONTROL = (
    (0x13010, "f3f7faff", "0bf01afc"),
    (0x1E848, "00" * 24, "10b5e8f7ddfb03490a781040d1f8d920104010bd5b020020"),
    (0x12D88, "91607047", "0bf04eba"),
    (0x1866C, "2c490870", "05f0e0fd"),
    (0x1E228, "00" * 24, "91600020034901e002490870c1f8d900e8f742b85b020020"),
)


RECONNECT = (
    (0x1E690, "00" * len(OBSERVER), OBSERVER.hex()),
    (0x1DC9C, "00" * 22, "0178a739c27c1143d0f8e800014301d1718801297047"),
    (0x1DE98, "00" * 18, "012f05d12089072802d19df8110005287047"),
    (0x1E4E8, "00" * 16, "012f02d1014b1b78002b70473a120020"),
    (0x1DFD0, "00f0c6ba", "00f010bc"),
)


def build(image: bytes) -> bytes:
    if build_mcu.sha256(image) != cover.REVERSE_SHA256:
        build_mcu.fail("expected the exact bidirectional Air 2 Pro Beam cover MCU")
    out = bytearray(image)
    for offset, before, after in HOOKS + DP_STARTUP + USB_CONTROL + RECONNECT:
        old, new = bytes.fromhex(before), bytes.fromhex(after)
        if len(old) != len(new) or out[offset:offset + len(old)] != old:
            build_mcu.fail(f"HVR3 reconnect guard mismatch at 0x{offset:05X}")
        out[offset:offset + len(old)] = new
    build_mcu.fix_container_crc(out)
    build_mcu.validate_container(out, "Air 2 Pro HVR3 reconnect v1")
    if build_mcu.sha256(out) != RECONNECT_SHA256:
        build_mcu.fail("HVR3 reconnect output differs from its pinned SHA-256")
    return bytes(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcu", type=Path, required=True, help=cover.REVERSE_NAME)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", type=Path)
    output.add_argument("--verify", type=Path)
    args = parser.parse_args()
    image = build(args.mcu.read_bytes())
    if args.verify:
        if args.verify.read_bytes() != image:
            parser.error("file differs from the rebuilt image")
    else:
        with args.out.open("xb") as target:
            target.write(image)
    print(f"{args.out or args.verify}  SHA-256 {build_mcu.sha256(image)}")


if __name__ == "__main__":
    main()
