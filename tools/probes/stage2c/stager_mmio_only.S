/*
 * Compact stage 2c stager: MMIO register dump only (op=3).
 *
 * Fits in the original 376-byte slot at 0x0820C680, so nothing beyond the
 * slot is ever written. Protocol is the same MB2 mailbox as the S5IIX stub:
 *
 *   +0x00 u64 src        MMIO base (32-bit physical address, 4-byte aligned)
 *   +0x08 u16 total      32-bit words to read (1..4096)
 *   +0x0A u16 req        host-written request number
 *   +0x0C u16 done       = req when finished
 *   +0x0E u16 n          counter snapshot
 *   +0x10 u16 op         must be 3
 *   +0x12 u16 cur        internal
 *   +0x16 u16 status     0 = ok, 0x0BAD = rejected
 *   +0x18 u64 src_done
 *
 * The words land at the read window 0x0FBC0000 and are cleaned to PoC so the
 * host can pick them up with 0x5C. Tail-calls the original 0x0820BDBC.
 */
        .text
        .global _start
_start:
        ldr     x16, =0x084024D0        /* counter */
        ldrh    w17, [x16]
        add     w9, w17, #1
        strh    w9, [x16]

        ldr     x16, =0x08400740        /* MB2 */
        ldrh    w9, [x16, #0x0a]        /* req */
        ldrh    w10, [x16, #0x0c]       /* done */
        cmp     w9, w10
        b.eq    out
        ldrh    w10, [x16, #0x12]       /* cur */
        cmp     w9, w10
        b.eq    1f
        strh    w9, [x16, #0x12]
1:
        ldr     x11, [x16]              /* src = MMIO base */
        ldrh    w12, [x16, #0x08]       /* total words */
        ldrh    w13, [x16, #0x10]       /* op */

        cmp     w13, #3
        b.ne    bad
        lsr     x15, x11, #32
        cbnz    x15, bad
        tst     w11, #3
        b.ne    bad
        cbz     w12, bad
        cmp     w12, #16384
        b.hi    bad

        ldr     x15, =0x0FBC0000        /* dst */
        mov     w14, w12
        dsb     sy
2:      cbz     w14, 3f
        ldr     w10, [x11], #4
        str     w10, [x15], #4
        sub     w14, w14, #1
        b       2b
3:
        dsb     sy
        ldr     x15, =0x0FBC0000
        lsl     w13, w12, #2
        add     x18, x15, x13
        mrs     x13, CTR_EL0
        ubfx    x13, x13, #16, #4
        mov     x14, #4
        lsl     x14, x14, x13
        mov     x10, x15
4:      dc      civac, x10
        add     x10, x10, x14
        cmp     x10, x18
        b.lo    4b
        dsb     sy

        ldr     x11, [x16]
        str     x11, [x16, #0x18]
        strh    wzr, [x16, #0x16]
        strh    w17, [x16, #0x0e]
        strh    w9, [x16, #0x0c]
        b       out
bad:
        mov     w10, #0xbad
        strh    w10, [x16, #0x16]
        mov     x10, #-1
        str     x10, [x16, #0x18]
        strh    w17, [x16, #0x0e]
        strh    w9, [x16, #0x0c]
out:
        ldr     x10, =0x0820BDBC
        br      x10
