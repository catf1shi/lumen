/*
 * stage 2c stager, extended with op=3 (MMIO register dump).
 *
 * Runs at the same place as the original 376-byte stub (0x0820C680), entered
 * by patching the halfword at 0x0820CC2C, and tail-calls the original target
 * 0x0820BDBC on the way out.
 *
 * Mailbox (MB2 = 0x08400740):
 *   +0x00 u64 src        DRAM source (op=1/2) or MMIO base (op=3)
 *   +0x08 u16 total      blocks (op=1/2) or 32-bit words (op=3)
 *   +0x0A u16 req        request number, written last by the host
 *   +0x0C u16 done       = req when finished
 *   +0x0E u16 n          counter snapshot
 *   +0x10 u16 op         1 = copy, 2 = zero, 3 = MMIO read
 *   +0x12 u16 cur        internal: request being processed
 *   +0x14 u16 progress   internal (op=1/2)
 *   +0x16 u16 status     0 = ok, 0x0BAD = rejected
 *   +0x18 u64 src_done
 *
 * op=3 reads `total` consecutive 32-bit words from the MMIO address `src`
 * into the read window (0x0FBC0000). The address must be 4-byte aligned and
 * fit in 32 bits; total is capped at 4096 words (16 KiB) so the window never
 * overflows.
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
        strh    wzr, [x16, #0x14]
1:
        ldr     x11, [x16]              /* src */
        ldrh    w12, [x16, #0x08]       /* total */
        ldrh    w13, [x16, #0x10]       /* op */
        ldrh    w14, [x16, #0x14]       /* progress */

        cmp     w13, #3
        b.eq    mmio

        /* ---- op 1/2: DRAM copy or zero fill, 64 KiB per round ---- */
        sub     w15, w12, #1
        cmp     w15, #3
        b.hi    bad
        sub     w15, w13, #1
        cmp     w15, #1
        b.hi    bad
        cmp     w14, w12
        b.hs    bad
        cmp     w13, #1
        b.ne    2f
        tst     x11, #0xfff
        b.ne    bad
        lsr     x15, x11, #32
        cmp     x15, #4
        b.ne    bad
2:
        ldr     x15, =0x0FBC0000        /* window */
        add     x15, x15, x14, lsl #16
        add     x11, x11, x14, lsl #16
        add     x18, x15, #0x10000
        bl      clean
        mov     x10, x15
        cmp     w13, #1
        b.ne    3f
4:      ldp     x13, x14, [x11], #0x10
        stp     x13, x14, [x10], #0x10
        cmp     x10, x18
        b.lo    4b
        b       5f
3:      stp     xzr, xzr, [x10], #0x10
        cmp     x10, x18
        b.lo    3b
5:
        dsb     sy
        mov     x10, x15
        bl      clean
        ldrh    w14, [x16, #0x14]
        add     w14, w14, #1
        strh    w14, [x16, #0x14]
        ldrh    w12, [x16, #0x08]
        cmp     w14, w12
        b.lo    out
        b       finish

        /* ---- op 3: MMIO register dump ---- */
mmio:
        lsr     x15, x11, #32
        cbnz    x15, bad
        tst     w11, #3
        b.ne    bad
        cmp     w12, #0
        b.eq    bad
        cmp     w12, #4096
        b.hi    bad
        ldr     x15, =0x0FBC0000        /* dst = window */
        mov     w14, w12
        dsb     sy
6:      cbz     w14, 7f
        ldr     w10, [x11], #4
        str     w10, [x15], #4
        sub     w14, w14, #1
        b       6b
7:
        dsb     sy
        ldr     x15, =0x0FBC0000
        lsl     w13, w12, #2
        add     x18, x15, x13
        bl      clean_range
        b       finish

        /* ---- helpers ---- */
clean:                                  /* clean [x15, x18) */
        mrs     x10, CTR_EL0
        ubfx    x10, x10, #16, #4
        mov     x12, #4
        lsl     x12, x12, x10
        mov     x10, x15
8:      dc      civac, x10
        add     x10, x10, x12
        cmp     x10, x18
        b.lo    8b
        dsb     sy
        ret

clean_range:                            /* clean [x15, x18) keeping x12 */
        mrs     x12, CTR_EL0
        ubfx    x12, x12, #16, #4
        mov     x13, #4
        lsl     x13, x13, x12
        mov     x10, x15
9:      dc      civac, x10
        add     x10, x10, x13
        cmp     x10, x18
        b.lo    9b
        dsb     sy
        ret

finish:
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
