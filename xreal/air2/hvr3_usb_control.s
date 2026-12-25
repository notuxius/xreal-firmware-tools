@ HVR3 USB control. Each block uses the same container offsets as dp_startup.s.
@ The timer drains the control queue even with USB off. Keep draining it so
@ discarded button events cannot fill the queue and block the producer.
@ offset 0x13010
    bl #0x1e848

@ offset 0x1e848
    push {r4, lr}
    bl #0x7008                 @ original dequeue, r0 = 0 or 1
    ldr r1, enabled
    ldrb r2, [r1]
    ands r0, r2                @ USB enabled = 1
    ldr r2, [r1, #0xd9]        @ SET_CONFIGURATION value at 0x20000334
    ands r0, r2                @ device has one configuration (value 1)
    pop {r4, pc}
.align 2
enabled: .word 0x2000025b

@ Bus reset tail and the physical switch back to DP invalidate the old
@ configuration. Reuse the stock EP6 completion handler for its busy byte.
@ offset 0x12d88
    b.w #0x1e228
@ offset 0x1866c
    bl #0x1e230

@ offset 0x1e228
reset:
    str r1, [r2, #8]           @ original device address reset (r1 = 0)
    movs r0, #0
    ldr r1, enabled
    b clear
detach:
    ldr r1, enabled
    strb r0, [r1]              @ original USB disable (r0 = 0)
clear:
    str r0, [r1, #0xd9]
    b.w #0x62c0                @ clears only EP6 busy, returns to caller
.align 2
enabled: .word 0x2000025b
