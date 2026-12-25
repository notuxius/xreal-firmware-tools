@ Air 2 Pro HVR3. Assemble each block separately in Thumb mode at the
@ indicated MCU container offset. Strip @ comments first.
@ offset 0x050f8
    movs r0, #1                 @ select DP in the original E0B8 initializer
@ offset 0x116ac
    bl #0x1e4c8                 @ DP pins
@ offset 0x116bc
    nop                         @ skip MCU I2S output setup
    nop
    nop                         @ skip USB device startup
    nop
@ offset 0x116e0
    bl #0x1e5e0                 @ load DP gain instead of waiting for USB
@ offset 0x01cf0
    ldr r0, [pc, #0x94]         @ 0x1d88, reuse gain at first speaker open
    ldrh r0, [r0, #6]
@ offset 0x1dc56
    b.w #0x3182                 @ USB address consumes the startup preference
@ offset 0x1e61e
    b.w #0x1e634                @ guarded Brightness + hold

@ offset 0x03172
    @ 166 eligible polls without USB addressing, just read live E0B8.
    @ DP is already active. Skip the converter's two forced retrains.
    cmp r0, #1
    bne #0x3182
    movs r0, #0xa7
    strb r0, [r5]
    bl #0x1e4de
    pop {r3, r4, r5, pc}
    nop

@ offset 0x1e4c8
route:
    push {r4, lr}
    bl #0x5a4c
    @ The stock DP routine touches I2S before gating its clock. Enable
    @ that clock as in 0x8618 without connecting the MCU audio pins.
    ldr r0, clock
    bl #0x21b0
    bl #0x1e04
    bl #0x5a70
    pop {r4, pc}
arm:                            @ 0x1e4de
    @ Join HVR after its converter-only gain write, with the same frame.
    push {r4, lr}
    b.w #0x1e6a6
.align 2
clock:   .word 0x7700001d

@ offset 0x1e5e0
gain:
    @ Same validated saved index and gain table as the stock DP switch.
    ldr r0, table
    ldr r1, index
    ldrb r1, [r1]
    ldrh r0, [r0, r1, lsl #1]
    ldr r1, amp
    strh r0, [r1, #6]
    bx lr
.align 2
table:   .word 0x20000d4c
index:   .word 0x20000d6c
amp:     .word 0x20000e4c

@ offset 0x1e634
usb:
    @ If a bridge read changed the cache, an inactive USB controller
    @ still needs the full DP-to-USB branch of the original toggle.
    ldr r1, enabled
    ldrb r1, [r1]
    ldr r0, cached
    cbnz r1, check
    movs r1, #1
    strb r1, [r0]
check:
    ldrb r1, [r0]
    b.w #0x1e622
.align 2
enabled: .word 0x2000025b
cached:  .word 0x2000037c
