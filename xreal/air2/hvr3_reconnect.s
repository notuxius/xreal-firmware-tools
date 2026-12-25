@ HVR3 with reconnect monitoring. Init, arm, DP startup and USB are unchanged.
@ Keep the state literal at 0x1e82c for init and arm, and stop at 0x1e848.
@ Phase 1 = first six-second window, 7 = seen healthy, watching for loss.
@ The other phases cannot send again until a complete good sample arrives.
@ r4 = state, r6 = bridge, r7 = phase. State+0 is the start of the current
@ sample window. State+4 is the time of the last poll (four ticks per ms).
@ offset 0x1e690
init:
    ldr r0, state
    movs r1, #0
    str r1, [r0]
    str r1, [r0, #4]
    str r1, [r0, #8]
    str r1, [r0, #12]
    b.w #0x1e4b8

@ Only the no-address path calls the saved gain helper here.
arm:
    push {r4, lr}
    bl #0xfd40
    ldr r4, state
    ldrb r0, [r4, #8]
    cbnz r0, armed
    bl #0x7c4c
    str r0, [r4]
    str r0, [r4, #4]
    movs r0, #1
    strb r0, [r4, #8]
armed:
    pop {r4, pc}

poll:
    push {r4,r5,r6,r7,lr}
    sub sp, #28
    bl #0x3140
    ldr r4, state
    ldrb r7, [r4, #8]
    cmp r7, #0
    beq done
    ldr r6, bridge
    ldr r0, session
    bl #0x1dc9c
    bne cancel
    bl #0x7c4c
    ldr r1, [r4, #4]
    subs r1, r0, r1
    cmp.w r1, #4000
    blo done
    str r0, [r4, #4]
    movs r0, #255
    movs r1, #224
    bl #0x59e0
    cmp r0, #0
    bne error
    adr r5, registers
    movs r7, #0
    movs r0, #1
    str r0, [sp, #4]
    movs r0, #50
    str r0, [sp, #8]
read:
    add r0, sp, #16
    add r0, r7
    movs r1, #0x43
    strb r1, [r0]             @ invalid sentinel for all six registers
    str r0, [sp]
    movs r3, #1
    ldr r0, i2c
    ldrb r2, [r5,r7]
    bl #0x7d14
    cmp r0, #0
    bne error
    bl #0x1de98
    beq done
    adds r7, #1
    cmp r7, #6
    blo read
    ldrb r7, [r4, #8]
    ldr r0, [sp, #16]
    ldrh.w r1, [sp, #20]
    ldrb r2, [r6, #7]
    cmp r2, #1
    bhi cancel
    lsls r2, r2, #8
    adds r2, #1
    cmp r1, r2
    bne cancel
    @ Accept native or scaled 2D classes. E088=5 and E090=11
    @ with E089=0 indicate a working link. A successful link re-arms HVR.
    bic r3, r0, #2
    ldr r2, good
    cmp r3, r2
    beq healthy
    cmp r7, #1
    beq candidate
    cmp r7, #7
    bne done
candidate:
    @ Require 00/02, 01/03, 02, 04. The last two bytes are fixed,
    @ so comparing the first two and B8/B6 compares all six bytes.
    bic r3, r3, #0x200
    ldr r2, stalled
    cmp r3, r2
    bne unstable
    @ E088=1 can persist while the Beam is physically disconnected.
    @ On a later loss, wait for training (3) before spending the retry.
    lsls r3, r0, #22          @ E088 bit 1 into N
    bmi training
    bl #0x1e4e8
    bne unstable
training:
    ldrb r2, [r4, #9]
    cbz r2, first
    ldrh r3, [r4, #10]
    uxth r5, r0
    cmp r3, r5
    bne changed
    ldrh r3, [r4, #14]
    cmp r3, r1
    beq count
changed:
    movs r2, #0
first:
    @ At startup keep the original deadline. After lock, give every
    @ new candidate its own six-second window, even across tick wrap.
    cmp r7, #1
    beq count
    ldr r3, [r4, #4]
    str r3, [r4]
count:
    adds r2, #1
    strb r2, [r4, #9]
save:
    strh r0, [r4, #10]
    lsrs r0, r0, #16
    strh r0, [r4, #12]
    strh r1, [r4, #14]
    cmp r2, #3
    blo done
    bl #0x7c4c
    ldr r1, [r4]
    subs r0, r0, r1
    movw r1, #24000
    cmp r0, r1
    bhs cancel
    ldr r0, session
    bl #0x1dc9c
    bne cancel
    ldrb r5, [r4, #15]
    ldrb r0, [r6, #7]
    cmp r5, r0
    bne cancel
    @ Latch before writing. A failed write is also locked out.
    movs r0, #5
    strb r0, [r4, #8]
    eor r5, r5, #1
    mov r1, r5
    movs r0, #0xb6
    bl #0x59e0
    cbnz r0, failed
    strb r5, [r6, #7]
done:
    add sp, #28
    pop {r4,r5,r6,r7,pc}
failed:
    movs r0, #6
    strb r0, [r4, #8]
    b done
healthy:
    movs r7, #7
    movs r2, #0
    strh r7, [r4, #8]
    b save
cancel:
    movs r0, #3
    b abort
error:
    movs r0, #4
    b abort
unstable:
    movs r0, #2
abort:
    @ While watching a later loss, discard the streak on a transient
    @ rather than spending the one retry or disabling future checks.
    ldrb r7, [r4, #8]
    cmp r7, #7
    beq clear
    cmp r7, #1
    bne done
    mov r7, r0
clear:
    strh r7, [r4, #8]
    b done

    .word 0                   @ keep page 7 and the literal pool in place
good: .word 0x0b000500
stalled: .word 0x04020100
@ Preserve all other pages. Byte 12 = 1 distinguishes this revision from
@ earlier HVR3 builds even when the two pairs present the same USB serial.
report:
    ldrb r2, [r0, #2]
    cmp r2, #7
    beq page
    b.w #0x1e560
page:
    push {r4, lr}
    movs r2, #13
    strh r2, [r1]
    adr r1, marker
    movs r2, #4
    bl copy
    ldr r1, state
    adds r1, #8
    movs r2, #8
    bl copy
    movs r2, #1
    strb r2, [r0]
    movs r0, #0
    pop {r4, pc}
copy:
    ldrb r3, [r1], #1
    strb r3, [r0], #1
    subs r2, #1
    bne copy
    bx lr
.align 2
state: .word 0x2001c4f0
bridge: .word 0x2000037a
session: .word 0x20000248
i2c: .word 0x40081000
registers: .byte 0x86,0x88,0x89,0x90,0xb8,0xb6
.align 2
marker: .byte 0x48,0x56,0x52,0x33

@ offset 0x1dc9c
@ r0 = session. Return Z set only for unattended 2D DP, USB fully off.
    ldrb r1, [r0]
    subs r1, #0xa7
    ldrb r2, [r0, #0x13]
    orrs r1, r2
    ldr r0, [r0, #0xe8]
    orrs r1, r0
    bne leave
    ldrh r1, [r6, #2]
    cmp r1, #1
leave:
    bx lr

@ offset 0x1de98
@ On a healthy link with no pending samples, stop after E086 and E088.
@ Called after each successful byte read. The caller owns the stack.
    cmp r7, #1
    bne resume
    ldrh r0, [r4, #8]
    cmp r0, #7
    bne resume
    ldrb.w r0, [sp, #17]
    cmp r0, #5
resume:
    bx lr

@ offset 0x1dfd0
    b.w #0x1e7f4

@ offset 0x1e4e8
@ E088=1 can qualify only at startup with the HDMI edge latch clear.
    cmp r7, #1
    bne leave_loss
    ldr r3, hdmi
    ldrb r3, [r3]
    cmp r3, #0
leave_loss:
    bx lr
hdmi: .word 0x2000123a
