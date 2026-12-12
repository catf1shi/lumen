# Flash Fast Line 2 display audit

Display Refresh Boost requests the stock high live-view mode during eligible manual-flash presses. Changing the flash timing preset preserves the display choice. Both boost options reached about 7 fps on the rear LCD in the reported camera tests. See [the final hardware findings](../../../docs/02-plugin-arch/149-闪光灯提速插件FLSHFST交接-2026-12-12.md).

## LCD eligibility

The two high-predicate BL sites chain their original callees exactly once. There is no second call to high, no AVIO setter and no direct write to the queue, veto or inhibit bytes.

1. At `0x11D255CB8` the veneer captures W19 (qualified exception), W20 (descriptor admission) and W21 (sampled input) before the C prologue. All three descriptor literals `0x11D2576F8/7728/77E8` point to `0x116E5A4A0`. With key 0 the initial W21 is 1, the initial W19 is 0, and the CCMP/CSET/ORR at `0x11D255D5C..68` sets W20 to 1. W19 and W21 have different uses by CB8. The descriptor test is never overridden.
2. At `0x11D255CD8` only output 0, class 6 can become 10 for this comparison. The additional LCD checks require route 1, auto policy, current key 0/1/17, normal AVIO source, lcdevf/ext/LcdRate all zero, outer state other than 4 and a fresh eligible shutter press. Class 5, 9, native 10, alternate snapshots and other outputs pass through. The original PLAY, state-4 and W21 tests still run.
3. During S2, the old `exc=1` bit only proved that exception processing was enabled. Context 0x201/202 fails the exclusion, and other contexts must pass `0x11D26B010`. When veto is 1 and the actual exception bit is clear, stock fails at `0x11D255CCC`. Only a sampled 17 with W20 set and the LCD checks above can lift that veto locally. This also requires veto=1, exception control nonzero, inhibit=1 and a captured (outer, inner) pair of (3,0x1001), (8,0x1001), (9,0x2003) or (3,0x2004).
4. Key 12 is tested **after** high succeeds. In the same burst window only, a result of 1 with Q[17]=0 can enter the regular edge setter. A live pending 1/2 stays untouched. A late LCD release with a pending request goes through the existing disabling validator. Neither the edge setter nor the inhibit promotes 1 to 2. The worker can do that at `0x11D35A88C`. Apply can already switch descriptors with Q=1 when current differs. Q[18] precedes Q[17] in priority and key 18 has its own worker path at `0x11D35A84C..858`. The plugin leaves both alone.

## Inputs

| Image | VA of byte zero | Bytes | SHA-256 |
|---|---|---:|---|
| S5M2 V3.7 decompressed PR | `0x11CA36000` | 36,029,824 | `ab9e862d6f1010f7d9b77c94a2aee02a0f0445816ac7a7afb9f9eb57ef203ceb` |
| S1R2 V1.6 decompressed PR | `0x11D3D6000` | 37,857,360 | `9193b8548aa09c1bc7bf53bc2c967c708201a07a71e3c88be70ed15617e742d5` |

The S5M2 lock veneers branch outside PR. Their target code was checked against the resident V3.7 RTOS at VA `0x10F926000` and the lock pair was also read back after QEMU cold boot. The two PR images establish the function and data addresses below. The direct-branch index at the end includes both BL and tail B.

## Functions and call sites

| Operation | S1R2 V1.6 | S5M2 V3.7 | Calling convention and effect |
|---|---|---|---|
| Physical route → raw key | `0x11DCAD770` | `0x11D2578C0` | No argument, key in W0. S5M2 returns 0 for non-EVF routes. On route 2, high flag 1 returns 17. Otherwise the return is 1 only for control byte +0xCC in {5,6} and byte +0x4FB equal to 1. |
| High predicate | `0x11DCAB200` | `0x11D255C20` | Boolean in low W0. S1R2 samples raw key twice at `0x11DCAB240/248`. S5M2 samples once at `0x11D255C5C` and saves the result in W21. |
| Low predicate and prior-latch qualification | `0x11DCC1DA0`, `0x11DCC1D20` | `0x11D26A2D0`, `0x11D26A240` | Low predicate saves raw key in W21 and qualified latch in W22. Latch helper takes the old latch in W0. |
| Composed display key and extended selector | `0x11DCAD510`, `0x11DCAD700` | `0x11D257830`, `0x11D257860` | S5M2 selectors return 17 immediately on high. Otherwise use the low predicate. Extended selector keeps the key in W19 and may select 2 when `0x11D35DE10` and Q[2] are both true. S1R2 has additional keys including 0x17, 0x19 and 0x1B. |
| First key consumer | `0x11DCC4290` calls at `0x11DCC42A4` | `0x11D26C240` calls at `0x11D26C254` and `0x11D26C260` | S1R2 saves one key in W20 and the IRQ token in W21. S5M2 calls the selector twice, passing each W0 to a different helper with an X1 stack destination. W20 holds the IRQ token. |
| Second key consumer | `0x11DCC5BA0` calls at `0x11DCC5BBC` | `0x11D26D650` calls at `0x11D26D66C` | W19 holds the chosen key across calls. On S5M2 the high branch enables Q[17] if necessary at `0x11D26D8BC`, clears Q[1] at `0x11D26D738`, then resets mode. The other branch clears Q[17] at `0x11D26D760`. |
| Two downstream EVF consumers | `0x11DDCB514`, `0x11D92AA74` | `0x11D35A884`, `0x11CF10C64` | Both S5M2 calls query the composed key. The first feeds the queue writer with W1=1. The second maps the key and copies the mapped mode into a pair of cached words. |
| Periodic high updater | `0x11DCB9754 → 0x11DCAB3C0` | `0x11D260C2C → 0x11D255D90` | Samples at `0x11DCAB3C4` / `0x11D255D94`. W19 preserves that boolean across another call. S1R2 chooses Q[25]/Q[26]. S5M2 writes Q[17] at BL `0x11D255DB4`. |
| Queue test, edge setter, unconditional setter, promotion | `0x11DCADA00`, `0x11DCAC7C0`, `0x11DCAC810`, `0x11DCAC630` | `0x11D257AD0`, `0x11D257630`, `0x11D257690`, `0x11D257370` | W0 is key, low W1 enables a setter. Q is an array of u32. Promotion can change Q[17] from 0 to 1 or 1 to 2. The S5M2 edge setter keeps W4 live across its private BL at `0x11D257658`. A general C callback there could clobber W4. |
| Queue priority selector and apply | `0x11DCAE560`, `0x11DCAC690` | `0x11D256B60`, `0x11D2573D0` | Read the active queue and descriptor. On S5M2, apply can promote a pending mode, publish its pointer at `0x11D25744C`, and publish the mirror at `0x11D257464`. |
| Periodic return path | `0x11DD52690 → 0x11E08A6F0` | `0x11D2ED630 → 0x11D6041D0` | Each masks W0 to its low byte and tails to RET. This path supplies no display acknowledgment. |
| Low-key updater | `0x11DCB9A74 → 0x11DCC1E70` | `0x11D260EB8 → 0x11D26A3A0` | Low predicate → W19. Subject to the stock gate, S5M2 tails to the edge setter with W0=1, W1=W19. An immediate return from this path does not certify a restored descriptor. |
| Reset mode | `0x11DCAD580` | `0x11D257500` | W0 is the key. Re-select sentinel is 0x20 / 0x16. The descriptor pointer, pending pointer, mirror and state word are published before the IRQ lock. Explicit reset call pairs are `0x11DCC5C4C/5F7C` and `0x11D26D748/D794`. |
| Key → descriptor pointer | `0x11DCAF8C0` | `0x11D259580` | Unsigned W0 indexes eight-byte pointers, X0 returns the pointer. The descriptor's key is at +8. |
| Descriptor builder and key → payload mapper | `0x11D929DD0`, `0x11DCAEDD0` | `0x11CF0FFF0`, `0x11D2589B0` | X0 is a 48-byte destination retained in X19. Builder reselects the key. Mapper takes W0 key, X1 scratch. Builder stores 3 at +0x18 and mapped W20 at +0x1C. Both builders have ten direct BL callers and one tail B. |
| IRQ save and restore | `0x11D3D6B4C → 0x10F9DCA60`, `0x11D3D62AC → 0x10F9DCB00` | `0x11CA3698C → 0x10F93CA30`, `0x11CA365DC → 0x10F93CAA0` | Reset saves the returned token in W19 and passes it back in W0. S5M2 masks local IRQ at `0x10F94CA24`, indexes by MPIDR affinity via `0x10F94CB18`, and restores DAIF at `0x10F94CA18` for the outermost owner. The shared barrier resolves to DSB SY at `0x11D5D99A0`. |
| Shooting phase dispatcher | `0x11DC4CFD0` | `0x11D1FD150` | W0 event, W20 phase from [X22+8]. Both contain the 0x1001 → 0x2003 transition. S5M2 records standby phase 3 at `0x11D1FD2D0`. |

## Data and policy

| Global or literal | S1R2 V1.6 | S5M2 V3.7 |
|---|---|---|
| Route control base / route byte / EVF high flag | `0x117E21D08 / 0x117E21E0F / 0x117E21F88` | `0x1172B9820 / 0x1172B9923 / 0x1172B9A83` |
| Policy base / halfword / high read / low read | `0x10F910000 / 0x10F92884A / 0x11DCAB25C / 0x11DCC1DD8` | `0x10F870000 / 0x10F88884A / 0x11D255C70 / 0x11D26A308` |
| B98 byte / PLAY word | `0x117D9487B / 0x117D9487C` | `0x116E51023 / 0x116E51024` |
| Low suppression / latch bytes | `0x117DA4460 / 0x117DA4461` | `0x116E5FB10 / 0x116E5FB11` |
| Queue base / Q[1] / high entry | `0x10FB1DE50 / 0x10FB1DE54 / 0x10FB1DEB8` | `0x10FA5D7E0 / 0x10FA5D7E4 / 0x10FA5D824` |
| High key | 26 | 17 |
| Current / pending / mirror pointers | `0x117D9DBE8 / 0x117D9DBF0 / 0x117D9DBF8` | `0x116E5A4A0 / 0x116E5A4A8 / 0x116E5A4B0` |
| Reset state / decoded output / two cleared bytes | `0x117D9DBB4 / 0x117D9DB78 / 0x117D9DBAE / 0x117D9DBAD` | `0x116E5A494 / 0x116E5A458 / 0x116E5A48C / 0x116E5A48B` |
| Descriptor pointer table | `0x11F5FEB60` | `0x11EAB3100` |
| Descriptor addresses for key 0 / 1 / high | `0x10FB1E1E8 / 0x10FB1E230 / 0x10FB1E1A0` | `0x10FA5DA30 / 0x10FA5DA78 / 0x10FA5D9E8` |
| Inner shooting phase word | `0x10FB1AAA8` | `0x10FA5A678` |

On S5M2 the high-policy nibble [15:12] equal to 1 forces true. With value 2, raw key 17 is necessary. The auto branch also checks B98, the capability result at `0x11D363480`, the combined W19 and W20 gates, AVIO class 10 at `0x11CE3F1A0(0)`, PLAY outside {2,3}, and the predicate at `0x11D25FF60`. Other nibble values yield false. For the low-policy nibble [7:4], 1 forces true and values other than 1 and 2 yield false. In auto mode the firmware needs support, a clear suppression gate, and either raw key 1 or a qualified prior latch. Raw key 17 alone does not select low. The qualification at `0x11D26A240` also considers the prior latch, route, +0xCC, +0x4FB, +0x224 and a helper. Both nibbles are read in place.

Of the eight S5M2 raw-key callers, `0x11CD331D8` builds a descriptor, `0x11CD34148/0x11CD341C4` can transform nonzero n to (2n+1) modulo 65536, `0x11CD34210` discards the result, `0x11CD4ABAC` saves it in W22, `0x11D264A68` saves it in W25, and the other two feed the high and low predicates. Rewriting the global raw-key function would change several unrelated consumers.

## S5M2 V3.7 eligibility and cadence

Display Refresh Boost (row index 4) cycles **OFF → LCD -> 120 → LCD+EVF -> 120 → OFF** (关 → 屏升120 → 屏+EVF升120 → 关). Bits [8:7] store the choice. The plugin requires either shutter GPIO bit (half 2, full 4), no playback key, PLAY outside {2,3}, B98 clear and a live matching manual flash. S2 → S1 stays eligible. Releasing both withdraws the request on the next sample. Inner phase further limits the burst exception. Non-2 route with physical key 0 qualifies in either enabled setting. Route 2 requires physical key 1 and the third setting. Native 17 passes through. The new rate and burst exceptions require the confirmed LCD route 1.

**Route provenance.** The selector at `0x11CF927E0` writes byte `0x115E47C1C` through the literal at `0x11CF92CA8`. Its default at `0x11CF9283C` writes 1, state 3 at `0x11CF928D8` writes 2 and state 2 at `0x11CF92958` writes W0 = 2. The pointer at `0x11CF8EBA8` goes into the producer’s +0x900 field at `0x11CF8EB50`. On a dirty update, `0x11CB2DF14` loads it and `0x11CB2E2A8/AC` copies byte +4 to `0x1150C85D0 + 0x103`. The bit-0 copy at `0x11CB2D8BC..C8` transfers 0x518 bytes to the destination passed by `0x11D360740..754`, giving `0x1172B9820 + 0x103 = 0x1172B9923`. The copy does no range filtering. This identifies 1 and 2 as explicit selector outputs. A zero during initialization or another indirect write is unproven on this camera. V3.7 `0x11D2578CC..E0` returns zero for **all** non-2 values. S1R2 reads +0x107 via `0x11DDE6C60` and compares against 2 at `0x11DCAD7A8`, with its own 25/26 selection.

The route-1 check at `0x11D2559BC` belongs to `0x11D2559A0` (caller `0x11D260EB4`). It uses the **bottom** policy nibble and +0x138 to decide a call to `0x11CF17790`. The separate low latch at `0x11D26A270..290` also distinguishes route 1. Neither guards the high predicate. Under the replay’s qualified prior latch, route 1 can fall back to key 1 while route 0 falls back to key 0. Both map to 60.

**Flash identity.** The old reader scanned all four lanes. A never-used lane was harmless, but a previously invalid or different lane could veto newer classifications indefinitely. Every CLASSIFY now compares against one shared aligned 64-bit publication. A change (including invalidation) gets a tag from the writer’s local counter and CPU number. Identical descriptors keep their generation across CPUs, preserving Round 5 handshake reuse. A→invalid→A cannot inherit the old handshake. The live CAT/SUB/B17 checks remain. A 0x7F identity still needs a matching request generation and mailbox 2. Before a valid classification there is no override.

| Stock auto-high gate | Result from the PR |
|---|---|
| Capability at `0x11D363480` | Requires `u16[0x1172BB2F2] > 12`. While the counter is at most 12, `0x11D366400` permits one increment per call if `u32[0x1172BE168]` is 2 or 4. The current call sees the increment. |
| W20 at `0x11D255CD0` | Tests the **current descriptor key** at +8. The comparisons with 3, 4, 5, the 6–11 range, and `(key & ~16) <= 1` admit 0, 1, 3–11, 16 and 17. A null pointer or key 18 fails. Both 60 fps routes can satisfy this gate. |
| W19 at `0x11D255CCC` | Requires `(u8[0x115D299CC] ^ 1) \| (exception & 1)` to be nonzero. The exception requires control byte `[0x1172B65E0+0xCD3]`, the shooting context at `0x115D299E8` to pass the exclusion at `0x11D26B0A0`, and qualification at `0x11D26B010`. The shooting path through `0x11CF1B640` can set the flag at `0x11CF1B694/6F0`. `0x11CF1A284/30C` clears it. An active shot can therefore have a temporary veto. |
| AVIO class 10 at `0x11D255CD8` | The input is 0. `0x11CE2BEF0` returns it unchanged. On this branch the settings snapshot from `0x11CE3DD10` needs +0x0C equal to zero, `0x11CE3E190(1,0)` outside {1, 2}, and snapshot +0x18 equal to 1. `0x11CE3F360` returns 10. |
| Outer state, playback, raw key | `0x11D25FF60` tests `u32[0x10FA5DF18] == 4`. State 4 vetoes auto-high on either route. B98, PLAY {2, 3} and the policy nibble remain stock. The direct rejection of a physical LCD raw key is `CMP W21,#17` at `0x11D255D08`. The raw substitution is local to high(). |

These predicates contain no unconditional LCD-route or flash-attached rejection. Passing them during any particular exposure depends on the live display and shooting state. Policy nibble 1 forces high even with a low raw key. The late validation preserves this case and native raw key 17.

**Tick and vetoes.** Callers `0x11CF1DD60`, `0x11D2618F0` and `0x11D2619A0` enter `0x11D260BB0`. A nonzero context byte from `0x11D25BFB0` (pointer at argument +0x28, byte +0x1F) leads to `0x11D260C2C`. Zero can skip the high tick entirely. There is no fixed tick count per exposure. At `0x11D255D94` high returns into W19. False reaches `0x11D255DB4` with enable 0 and clears a pending 1 or 2. True first calls `0x11D2605B0(12)`. The load at `0x11D26060C` reads `0x10FA5DF38`. Nonzero skips the setter, leaving Q unchanged. Zero allows the edge setter to raise **0 → 1**. Repeated enables leave 1 alone. A shooting veto can therefore prevent entry or cancel a request even while S2 remains down. See LCD eligibility above for the narrow LCD exceptions.

**Consumers.** Both composed selectors return 17 immediately on high. The extended selector’s Q[2] alternative runs only on the low path. `0x11D26C240` samples two fields under the IRQ lock before branching on its argument. `0x11CF10C64` maps the composed key and copies the +0x1C result into both cache words. When reached, `0x11D35A884/88C` requests the composed key unconditionally and may promote Q[17] **1 → 2**. None of these sites requires EVF.

Refresh at `0x11D26D650` runs from `0x11D2C2E30` or `0x11D2C307C`. Current modes 6–11, 16, 17, 0, 1, 13 and 14 reach the selector. Mode 20 also checks `0x11D269740`, and mode 15 checks `0x11D2622F0/22A0`. Other modes can exit before selection. The subsequent context branches manage competing queue entries. On 17, W19 survives to `0x11D26D724`. Empty Q invokes the setter at `0x11D26D8BC`, pending Q skips it. Both paths clear Q[1] and reset. The low path clears Q[17] at `0x11D26D760`. A stale explicit high revoked after sampling now also clears pending Q[17] through the stock edge setter before low reset. The independent low updater can reassert Q[1] on EVF 60.

**Queue priority.** `0x11D256B60` scans 22 words at `0x11EAB2E90`. Key 17 occurs at zero-based index 18 and key 1 at index 20. Either nonzero queue value enters the same check. If current differs, the selector calls the candidate descriptor’s +0x10 transition function. The resident RTOS descriptor for 17 points to `0x11D259050`, which returns 1. With 17 and 1 competing, 17 wins from either stock route. Higher-priority modes and the special current-19 escape retain precedence. `0x11D2573D0` receives a single selected key, publishes pending and mirror, and consumes a promoted request. The low predicate and Q[1] updater retain their original instructions.

**Mapped rate.** Apply and `0x11D2589B0` both use `0x11D25B6F0`. The photo fixture selects the base family through `0x11D25A3D0`, `0x11D25AE70` and `0x11D25D4E0`. Literal `0x11D25D760` points to `0x11EAB4FD8`, with 14 rows of 24 bytes at `0x11EAB50F8`. Rows 0/1/2 contain (key, mode, rate) = (0,0,60), (1,1,60), (17,2,120). The unpacker at `0x11D25B130` puts mode at +0x1C and rate at +0x20. The builder copies both into the reset output. The tested route does not gate this lookup. Other settings can select different tables. A missing token can return zero, and the rate accessor at `0x11D25AF10` defaults to 60 on invalid lookup. A queue bit alone cannot certify a panel clock change.

## Camera hooks

The eleven sites below implement the display request. The shared raw-key hook at `0x11D2578C0` returns the original value and clears burst continuation on release or playback. All 22 functional hook sites use full-word fingerprints.

| Site | Stock word | ABI and purpose |
|---|---|---|
| `0x11D255C5C` | `0x94000719` | BL to the no-argument raw selector. Supply 17 to the high predicate when eligible. Stock saves the result in W21. |
| `0x11D255CB8` | `0x97F30DE2` | BL to the shooting veto reader. Preserve the firmware caller’s W19–21 and LR through a tail transfer to the sampler. |
| `0x11D255CD8` | `0x97EFA532` | BL to the AVIO rate query. Pass W0 to the original, then qualify the local result. |
| `0x11D255DB4` | `0x9400061F` | BL to the edge setter. Resample eligibility at the saved-decision write. W0=17, W1=W19. X2–X7 carry no input contract. The setter defines W4 internally at +0x1C and uses it after its private promotion call. The hook chains the setter and returns its W0 result. |
| `0x11D255DC8` | `0x940029FA` | Chain the key-12 inhibit after a positive sample. Handle empty-queue burst entry and late LCD revocation. |
| `0x11D26D8BC` | `0x97FFA775` | BL to the unconditional setter with W0=W19 and W1=1. Revalidate the high refresh request after the extended selector. |
| `0x11D35A88C` | `0x97FBF381` | BL to the same setter with W0 from the composed selector, W1=1. Revalidate a worker request before promotion. |
| `0x11D257500` | `0xA9BF7BF3` | Inline reset entry. The Core relocation decoder accepts `STP X19,X30,[SP,#-16]!`. Take the accepted key in W0 before any publication. On a revoked high request run the stock low predicate, including its latch and suppression policy. |
| `0x11CF10008` | `0x940D1E0A` | BL to the composed selector inside the descriptor builder. X0 still holds the builder destination, also saved in X19. Only the active reset output `0x116E5A458` on the owning core consumes the transaction’s key. Other buffers chain the original selector. |
| `0x11D26C25C` | `0x97FFCA59` | BL to the first field helper, W0=key and X1=SP+0x30. Chain the helper and save its selected display key on this core for the adjacent call when boost is enabled. |
| `0x11D26C260` | `0x97FFAD74` | BL to the no-argument selector under the same stock IRQ lock. Consume the saved key for the second field, then clear it. Other selections use the original call. |

The explicit reset callers are `0x11D26D748/D794`. `0x11D25761C` and `0x11D379498` pass sentinel 0x16. For an enabled auto-policy sentinel the wrapper first runs the composed high/low selection, equivalent to the sentinel branch at `0x11D257580`. It resolves stale high and the stock fallback before entering the critical section. The wrapper takes the original nestable IRQ-save veneer and records key+1 for this CPU, preserving any previous pin. Firmware publishes current, clears pending, publishes mirror, takes its nested IRQ token in W19, and invokes the builder at `0x11D257550`. The builder uses the pinned low or high key throughout the reset. The original code passes W19 to unlock at `0x11D257558`. On return the wrapper restores the prior pin and its own token. The veneers mask local IRQ and restore the outer caller’s DAIF. They provide CPU-local scope.

On teardown the plugin disables itself, removes every installed hook in reverse order and clears its private state, including transaction pins. The callback does zero SD I/O and makes zero firmware display calls. After a high frame, the stock high updater clears Q[17] and the stock display refresh/reset rebuilds the descriptor. The return from the periodic updater can still report its original sample in W19 even when its write was correctly cancelled.

## Direct branch index

Each row lists the aligned immediate B/BL instructions targeting the named entry in that PR image. Indirect dispatch is outside what an immediate-branch scan can establish. The accessor rows include callers elsewhere in the image so that additional consumers are visible when considering a hook.

### S5M2 V3.7

| Function | Entry VA | Direct caller VAs |
|---|---|---|
| Raw key | `0x11D2578C0` | `0x11CD331D8`, `0x11CD34148`, `0x11CD341C4`, `0x11CD34210`, `0x11CD4ABAC`, `0x11D255C5C`, `0x11D264A68`, `0x11D26A2E0` |
| High predicate | `0x11D255C20` | `0x11D255D94`, `0x11D257580`, `0x11D257834`, `0x11D257864` |
| Low predicate | `0x11D26A2D0` | `0x11D257590`, `0x11D257844`, `0x11D257874`, `0x11D26A3A4` |
| Low latch qualification | `0x11D26A240` | `0x11D26A2F4` |
| Composed key | `0x11D257830` | `0x11CF10008`, `0x11CF10C64`, `0x11D26C254`, `0x11D26C260`, `0x11D35A884` |
| Extended key | `0x11D257860` | `0x11D26D66C` |
| First key consumer | `0x11D26C240` | `0x11D26D56C`, `0x11D26D598`, `0x11D26D5A4`, `0x11D26D5B4`, `0x11D26D5C0`, `0x11D26D5CC`, `0x11D26D5DC`, `0x11D26D5E8`, `0x11D26D5F4`, `0x11D2D4CBC`, `0x11D2D4CCC`, `0x11D2D4D08` |
| Second key consumer | `0x11D26D650` | `0x11D2C2E30`, `0x11D2C307C` |
| High updater | `0x11D255D90` | `0x11D260C2C` |
| Low updater | `0x11D26A3A0` | `0x11D260EB8` |
| Queue edge setter | `0x11D257630` | `0x11D255DB4`, `0x11D260F60`, `0x11D261C18`, `0x11D262E74`, `0x11D262E8C`, `0x11D262EB0`, `0x11D26A3C8`, `0x11D359E40`, `0x11D35A73C`, `0x11D35DDA8`, `0x11D35DDC4` |
| Queue unconditional setter | `0x11D257690` | `0x11CDF9A70`, `0x11D1FB498`, `0x11D1FB4A4`, `0x11D1FB4B0`, `0x11D1FB788`, `0x11D260C80`, `0x11D260FAC`, `0x11D262D60`, `0x11D262D6C`, `0x11D262D78`, `0x11D262ECC`, `0x11D262EDC`, `0x11D262EF0`, `0x11D262F08`, `0x11D2676D0`, `0x11D267748`, `0x11D269A40`, `0x11D269AE4`, `0x11D269B00`, `0x11D26C1D8`, `0x11D26D694`, `0x11D26D6A0`, `0x11D26D6AC`, `0x11D26D6B8`, `0x11D26D6C4`, `0x11D26D6D0`, `0x11D26D6DC`, `0x11D26D6E8`, `0x11D26D6F4`, `0x11D26D700`, `0x11D26D714`, `0x11D26D738`, `0x11D26D760`, `0x11D26D784`, `0x11D26D7BC`, `0x11D26D89C`, `0x11D26D8AC`, `0x11D26D8BC`, `0x11D26D8F0`, `0x11D358864`, `0x11D358904`, `0x11D35891C`, `0x11D358930`, `0x11D358954`, `0x11D358990`, `0x11D3589B4`, `0x11D3589C8`, `0x11D3589DC`, `0x11D358A3C`, `0x11D359E78`, `0x11D35A780`, `0x11D35A78C`, `0x11D35A798`, `0x11D35A7A4`, `0x11D35A7B0`, `0x11D35A7BC`, `0x11D35A88C`, `0x11D35A89C`, `0x11D35A8B4`, `0x11D35A8CC`, `0x11D35A8E4`, `0x11D35DDDC`, `0x11D35DDE8`, `0x11D35DDF8`, `0x11D37A210`, `0x11D37A36C` |
| Queue promotion | `0x11D257370` | `0x11D257658`, `0x11D25769C`, `0x11D25818C`, `0x11D2583B0`, `0x11D258D28` |
| Queue test | `0x11D257AD0` | `0x11CD25144`, `0x11CD254CC`, `0x11CDF8B0C`, `0x11CDF99F4`, `0x11CDF9A00`, `0x11CDF9A0C`, `0x11CDF9AFC`, `0x11CDF9D38`, `0x11CF107E0`, `0x11D1FDB28`, `0x11D1FDDD8`, `0x11D255DA8`, `0x11D255EE4`, `0x11D255F18`, `0x11D255F28`, `0x11D25A504`, `0x11D25A550`, `0x11D25A568`, `0x11D25A584`, `0x11D25B1D4`, `0x11D25B1F0`, `0x11D25B55C`, `0x11D25B594`, `0x11D25B744`, `0x11D260AF4`, `0x11D260B04`, `0x11D261FF4`, `0x11D262498`, `0x11D2624B4`, `0x11D2624C4`, `0x11D2625D4`, `0x11D262600`, `0x11D262654`, `0x11D2626AC`, `0x11D2626BC`, `0x11D26288C`, `0x11D2628B4`, `0x11D262F14`, `0x11D262F80`, `0x11D26A3B8`, `0x11D26C09C`, `0x11D26C0BC`, `0x11D26C11C`, `0x11D26C1E4`, `0x11D26D724`, `0x11D26D770`, `0x11D26D7A8`, `0x11D358DC8`, `0x11D359828`, `0x11D359E58`, `0x11D35DD28`, `0x11D35DD38`, `0x11D35DD48`, `0x11D35DD58`, `0x11D35DD68`, `0x11D35DD78`, `0x11D35DD90`, `0x11D35DDB0`, `0x11D35DEC4`, `0x11D35DF1C`, `0x11D36ABB0`, `0x11D36AD38`, `0x11D36B1DC`, `0x11D375B28`, `0x11D37A400`, `0x11D37A500` |
| Queue priority | `0x11D256B60` | `0x11D25812C`, `0x11D258338`, `0x11D258678`, `0x11D2586EC` |
| Queue apply | `0x11D2573D0` | `0x11D258160`, `0x11D258350` |
| Reset mode | `0x11D257500` | `0x11D25761C`, `0x11D26D748`, `0x11D26D794`, `0x11D379498` |
| Descriptor lookup | `0x11D259580` | `0x11D256BC4`, `0x11D257434`, `0x11D25750C`, `0x11D25759C`, `0x11D2575F8` |
| Descriptor builder | `0x11CF0FFF0` | `0x11CF127A4`, `0x11CF127B0`, `0x11CF127BC`, `0x11CF13DDC`, `0x11CF13DEC`, `0x11CF13DF8`, `0x11CF13E00`, `0x11CF13E0C`, `0x11CF13E18`, `0x11D257550`, `0x11D35C168` |
| Payload mapper | `0x11D2589B0` | `0x11CF10010`, `0x11CF10C6C`, `0x11D1FB680`, `0x11D2C8E90`, `0x11D2C8F30`, `0x11D2DA954`, `0x11D36E0B4`, `0x11D36E13C`, `0x11D36E1E8`, `0x11D36E228`, `0x11D36E278`, `0x11D36E334`, `0x11D39EE30` |
| Shooting phase dispatcher | `0x11D1FD150` | `0x11CF1D938`, `0x11D1FB600`, `0x11D1FD4F4`, `0x11D1FD5C0`, `0x11D1FD5C8`, `0x11D1FD8E0`, `0x11D1FD900`, `0x11D1FD90C`, `0x11D1FD948`, `0x11D1FD96C`, `0x11D1FD984`, `0x11D25FCA0`, `0x11D2609E8`, `0x11D260A5C`, `0x11D2612F4`, `0x11D2617A0`, `0x11D261EC4`, `0x11D26C5C8`, `0x11D26C958`, `0x11D26C9F0`, `0x11D35C850` |
| Periodic return | `0x11D2ED630` | `0x11D160EE8`, `0x11D255DC0` |

### S1R2 V1.6

| Function | Entry VA | Direct caller VAs |
|---|---|---|
| Raw key | `0x11DCAD770` | `0x11D6F2B68`, `0x11D6F3018`, `0x11D70C448`, `0x11D7324BC`, `0x11DCAB240`, `0x11DCAB248`, `0x11DCAB8EC`, `0x11DCABB3C`, `0x11DCBC9A8`, `0x11DCBC9B0`, `0x11DCC1DB0` |
| High predicate | `0x11DCAB200` | `0x11DCAB3C4`, `0x11DCAD524` |
| Low predicate | `0x11DCC1DA0` | `0x11DCAD55C`, `0x11DCC1E74` |
| Low latch qualification | `0x11DCC1D20` | `0x11DCC1DC4` |
| Composed key | `0x11DCAD510` | `0x11D929DE8`, `0x11D92AA74`, `0x11DCAD600`, `0x11DCAD704`, `0x11DDCB514` |
| Extended key | `0x11DCAD700` | `0x11DCC42A4`, `0x11DCC5BBC` |
| First key consumer | `0x11DCC4290` | `0x11DCC5968`, `0x11DCC597C`, `0x11DCC59D8`, `0x11DCC59F0`, `0x11DCC59FC`, `0x11DCC5A08`, `0x11DCC5A14`, `0x11DCC5A30`, `0x11DCC5A40`, `0x11DCC5A4C`, `0x11DCC5A60`, `0x11DCC5A6C`, `0x11DCC5A7C`, `0x11DCC5A94`, `0x11DCC5AA0`, `0x11DCC5AB0`, `0x11DCC5ABC`, `0x11DCC5AC8`, `0x11DCC5AD4`, `0x11DCC5AE4`, `0x11DCC5AF4`, `0x11DCC5B00`, `0x11DCC5B10`, `0x11DCC5B1C`, `0x11DCC5B28`, `0x11DCC5B34`, `0x11DCC5B40`, `0x11DD363DC`, `0x11DD363EC`, `0x11DD36428` |
| Second key consumer | `0x11DCC5BA0` | `0x11DD21C30`, `0x11DD21E6C` |
| High updater | `0x11DCAB3C0` | `0x11DCB9754` |
| Low updater | `0x11DCC1E70` | `0x11DCB9A74` |
| Queue edge setter | `0x11DCAC7C0` | `0x11DCAB400`, `0x11DCAB40C`, `0x11DCAB444`, `0x11DCAB450`, `0x11DCABB08`, `0x11DCABB18`, `0x11DCABB50`, `0x11DCABB64`, `0x11DCB8888`, `0x11DCB9B14`, `0x11DCBACEC`, `0x11DCBACF8`, `0x11DCBAD04`, `0x11DCBAD10`, `0x11DCBAD1C`, `0x11DCBAD28`, `0x11DCBAD44`, `0x11DCC1E98`, `0x11DDCA5E8`, `0x11DDCB33C`, `0x11DDCEF74`, `0x11DDCEF98` |
| Queue unconditional setter | `0x11DCAC810` | `0x11D7C653C`, `0x11DC4B724`, `0x11DC4B730`, `0x11DC4B73C`, `0x11DC4B998`, `0x11DCB997C`, `0x11DCB9AE0`, `0x11DCBAC6C`, `0x11DCBAC78`, `0x11DCBAC84`, `0x11DCBAC90`, `0x11DCBAC9C`, `0x11DCBACA8`, `0x11DCBACB4`, `0x11DCBAD74`, `0x11DCBADB8`, `0x11DCBADC4`, `0x11DCBADE0`, `0x11DCBADEC`, `0x11DCBADF8`, `0x11DCBAE04`, `0x11DCBAE10`, `0x11DCBAE1C`, `0x11DCBAE28`, `0x11DCBAE6C`, `0x11DCBAE7C`, `0x11DCBAE88`, `0x11DCBAE94`, `0x11DCBAF04`, `0x11DCBAF0C`, `0x11DCBAF1C`, `0x11DCBAF80`, `0x11DCBAF8C`, `0x11DCBAF98`, `0x11DCBAFA4`, `0x11DCBAFB0`, `0x11DCBAFBC`, `0x11DCBAFC8`, `0x11DCBAFD4`, `0x11DCBAFE0`, `0x11DCBB000`, `0x11DCBB00C`, `0x11DCBB030`, `0x11DCC0050`, `0x11DCC00D0`, `0x11DCC348C`, `0x11DCC3498`, `0x11DCC34A4`, `0x11DCC34B0`, `0x11DCC34BC`, `0x11DCC34C8`, `0x11DCC34D4`, `0x11DCC34E0`, `0x11DCC34F0`, `0x11DCC350C`, `0x11DCC3518`, `0x11DCC3524`, `0x11DCC3530`, `0x11DCC353C`, `0x11DCC3548`, `0x11DCC3558`, `0x11DCC41F8`, `0x11DCC5BE4`, `0x11DCC5C00`, `0x11DCC5C24`, `0x11DCC5C30`, `0x11DCC5C3C`, `0x11DCC5C64`, `0x11DCC5C88`, `0x11DCC5CA8`, `0x11DCC5DC4`, `0x11DCC5E2C`, `0x11DCC5E3C`, `0x11DCC5E4C`, `0x11DCC5E5C`, `0x11DCC5E90`, `0x11DCC5EB0`, `0x11DCC5EBC`, `0x11DCC5EF8`, `0x11DCC5F1C`, `0x11DCC5F48`, `0x11DCC5F6C`, `0x11DDC87B4`, `0x11DDC8854`, `0x11DDC8868`, `0x11DDC8880`, `0x11DDC8A50`, `0x11DDC8A9C`, `0x11DDC8B10`, `0x11DDC8B24`, `0x11DDC8B38`, `0x11DDC8B4C`, `0x11DDCA620`, `0x11DDCB380`, `0x11DDCB38C`, `0x11DDCB398`, `0x11DDCB3A4`, `0x11DDCB3B0`, `0x11DDCB3BC`, `0x11DDCB3C8`, `0x11DDCB3D4`, `0x11DDCB3E0`, `0x11DDCB51C`, `0x11DDCB52C`, `0x11DDCB548`, `0x11DDCB564`, `0x11DDCB580`, `0x11DDCB59C`, `0x11DDCB5B8`, `0x11DDCEFB0`, `0x11DDCEFBC`, `0x11DDCEFC8`, `0x11DDCEFD4`, `0x11DDCEFE0`, `0x11DDCEFEC`, `0x11DDCEFFC`, `0x11DDEBEC0`, `0x11DDEC01C` |
| Queue promotion | `0x11DCAC630` | `0x11DCAC7E0`, `0x11DCAC81C`, `0x11DCAE6E8`, `0x11DCAE950`, `0x11DCAF11C` |
| Queue test | `0x11DCADA00` | `0x11D6E44C4`, `0x11D6E4834`, `0x11D7C5A20`, `0x11D7C64C4`, `0x11D7C64D8`, `0x11D7C64E4`, `0x11D7C65D4`, `0x11D7C667C`, `0x11D7C668C`, `0x11D7C66A0`, `0x11D7C66C4`, `0x11D7C682C`, `0x11D928B38`, `0x11D92A6E0`, `0x11DC4D9A8`, `0x11DC4DC9C`, `0x11DC4DCAC`, `0x11DC4DCBC`, `0x11DCAB3F4`, `0x11DCAB438`, `0x11DCAB564`, `0x11DCAB598`, `0x11DCAB5A8`, `0x11DCAB5B8`, `0x11DCAB5C8`, `0x11DCAB5D8`, `0x11DCAB5E8`, `0x11DCABA70`, `0x11DCABAF4`, `0x11DCABB30`, `0x11DCABB6C`, `0x11DCABB78`, `0x11DCAF9F8`, `0x11DCAFB1C`, `0x11DCAFBFC`, `0x11DCAFCA8`, `0x11DCB0A60`, `0x11DCB0A7C`, `0x11DCB12E4`, `0x11DCB22BC`, `0x11DCB22F4`, `0x11DCB2434`, `0x11DCB8C84`, `0x11DCB9588`, `0x11DCB9598`, `0x11DCB95F4`, `0x11DCBA33C`, `0x11DCBA35C`, `0x11DCBA3C0`, `0x11DCBA3D0`, `0x11DCBACD8`, `0x11DCBAEA4`, `0x11DCBAF28`, `0x11DCBAF38`, `0x11DCBAF48`, `0x11DCBBD24`, `0x11DCBE488`, `0x11DCBE89C`, `0x11DCBE8AC`, `0x11DCBE9D8`, `0x11DCBEA38`, `0x11DCBEA48`, `0x11DCBEA58`, `0x11DCBEA68`, `0x11DCC1E88`, `0x11DCC407C`, `0x11DCC409C`, `0x11DCC40BC`, `0x11DCC40DC`, `0x11DCC413C`, `0x11DCC4204`, `0x11DCC4224`, `0x11DCC4244`, `0x11DCC5C10`, `0x11DCC5C74`, `0x11DCC5C94`, `0x11DCC5F08`, `0x11DCC5F58`, `0x11DDC9F14`, `0x11DDC9F24`, `0x11DDC9F34`, `0x11DDCA600`, `0x11DDCBA5C`, `0x11DDCEEC8`, `0x11DDCEED8`, `0x11DDCEEE8`, `0x11DDCEEF8`, `0x11DDCEF08`, `0x11DDCEF18`, `0x11DDCEF28`, `0x11DDCEF38`, `0x11DDCEF50`, `0x11DDCEF78`, `0x11DDCF0BC`, `0x11DDCF108`, `0x11DDCF118`, `0x11DDCF128`, `0x11DDDB4F8`, `0x11DDDB524`, `0x11DDDB544`, `0x11DDDB564`, `0x11DDDB584`, `0x11DDDB5AC`, `0x11DDDBC74`, `0x11DDDE780`, `0x11DDDE7FC`, `0x11DDDE8A0`, `0x11DDDE904`, `0x11DDDE9A0`, `0x11DDDEA04`, `0x11DDDFA94`, `0x11DDDFABC`, `0x11DDDFAE0`, `0x11DDE017C`, `0x11DDE0354`, `0x11DDE0578`, `0x11DDE70C8`, `0x11DDEC0B0`, `0x11DDEC1B0` |
| Queue priority | `0x11DCAE560` | `0x11DCAE67C`, `0x11DCAE718`, `0x11DCAE8D0`, `0x11DCAEA8C` |
| Queue apply | `0x11DCAC690` | `0x11DCAE6BC`, `0x11DCAE8F0` |
| Reset mode | `0x11DCAD580` | `0x11DCAD6A0`, `0x11DCAD6DC`, `0x11DCC5C4C`, `0x11DCC5F7C`, `0x11DDEB0D8` |
| Descriptor lookup | `0x11DCAF8C0` | `0x11DCAC6F4`, `0x11DCAD58C`, `0x11DCAD604`, `0x11DCAD66C`, `0x11DCAD6A8`, `0x11DCAE4D0`, `0x11DCAE5C4` |
| Descriptor builder | `0x11D929DD0` | `0x11D92C660`, `0x11D92C66C`, `0x11D92C678`, `0x11D92E48C`, `0x11D92E49C`, `0x11D92E4A8`, `0x11D92E4B0`, `0x11D92E4BC`, `0x11D92E4C8`, `0x11DCAD5D0`, `0x11DDCD268` |
| Payload mapper | `0x11DCAEDD0` | `0x11D929DF0`, `0x11D92AA7C`, `0x11DD28730`, `0x11DD287B0`, `0x11DDE0190`, `0x11DDE0234`, `0x11DDE0290`, `0x11DDE0368`, `0x11DDE0474`, `0x11DDE04DC`, `0x11DDE0544`, `0x11DDE058C`, `0x11DDE05C8`, `0x11DDE05EC`, `0x11DDE0610`, `0x11DDE0698`, `0x11DDE06B0`, `0x11DDE06F4`, `0x11DE13900` |
| Shooting phase dispatcher | `0x11DC4CFD0` | `0x11D935B38`, `0x11DC4B798`, `0x11DC4D374`, `0x11DC4D440`, `0x11DC4D448`, `0x11DC4D760`, `0x11DC4D780`, `0x11DC4D78C`, `0x11DC4D7C8`, `0x11DC4D7EC`, `0x11DC4D804`, `0x11DCB6FA0`, `0x11DCB84DC`, `0x11DCB8B4C`, `0x11DCB9374`, `0x11DCB9488`, `0x11DCB94FC`, `0x11DCC4938`, `0x11DCC4CF8`, `0x11DCC4D90`, `0x11DDCD854` |
| Periodic return | `0x11DD52690` | `0x11DBAC650`, `0x11DCAB418`, `0x11DCAB45C` |
