"""Read the Air 2 Pro video recovery report over USB without changing its state."""

from contextlib import closing

from xreal import mcu_flash

PHASES = ("not armed", "observing", "unmatched status", "canceled", "read error",
          "retry sent", "write error", "watching for reconnect")
REGISTERS = "E086/E088/E089/E090/E0B8/E0B6"


def describe(payload: bytes) -> str:
    # HID may include padding after the 13-byte report.
    if len(payload) < 13 or payload[:4] != b"HVR3" or payload[12] != 1:
        raise ValueError("expected an HVR3 reconnect v1 reply on page 7")
    phase, count = payload[4:6]
    if phase >= len(PHASES) or count > 3:
        raise ValueError("invalid video recovery state")
    text = f"HVR3 reconnect v1  {PHASES[phase]}  matched samples={count}"
    if count or phase == 7:
        text += f"  {REGISTERS}=" + payload[6:12].hex("/").upper()
    return text


def main() -> None:
    try:
        device = mcu_flash.unique_connection()
        if device.model != mcu_flash.AIR2_PRO or device.mode != "APP":
            raise ValueError("connect one Air 2 Pro in APP mode with USB audio")
        with closing(mcu_flash.Dev(device)) as app:
            reply = app.request(0x2B, b"\xa7\xad\x07", timeout=2)
        if reply["status"]:
            raise ValueError("this MCU did not accept diagnostic page 7")
        print(describe(reply["payload"]))
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
