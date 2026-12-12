"""mods/_template -- Template for adding a new S5M2 V3.7 firmware feature mod.

How to add a new feature safely without breaking existing features:
  1. Copy `mods/_template/` to `mods/<your_feature>/` and implement `apply()` and `verify_static()`.
  2. Register your mod class in `mods/registry.py` (`get_registered_mods()`).
  3. Add your feature's QEMU UI/functional verification step to `mods/verify_qemu.py` (keeping all prior checks!).
  4. Run static conflict & regression tests:
       python3 -m unittest mods/test_mods.py tools/test_boot_guard.py
  5. Build the FULL combined package (`python3 mods/build.py --features all --key <KEY>`),
     install via the official QEMU updater, verify `nand_boot_guard.py`, and pass the full cold-boot QEMU regression suite.
"""
from __future__ import annotations

from typing import Dict

from mods.registry import FirmwareMod, ModContext, ModVerifyError


class ExampleFeatureMod(FirmwareMod):
    name = "example_feature"
    aliases = ()
    summary = "Short one-line description of what this firmware mod adds"
    partitions = ()  # e.g. ("06u_raw", "07_postboot1")
    qemu_checks = (
        "Describe what must be visibly verified by screenshot in QEMU cold boot",
    )

    def apply(self, ctx: ModContext) -> Dict[str, bytes]:
        """Compute this feature's patch independently on `ctx.stock_parts`.

        Do NOT mutate `ctx.stock_parts` in place; copy into a `bytearray(...)` first.
        Return ONLY the partitions modified by this feature.
        """
        raise NotImplementedError

    def verify_static(self, merged: Dict[str, bytes], stock: Dict[str, bytes]) -> None:
        """Verify EVERY critical invariant of this feature inside the final merged multi-feature image.

        This runs automatically on ALL registered mods whenever ANY new feature is added,
        guaranteeing that future features cannot silently overwrite or break earlier ones.
        """
        raise ModVerifyError("Implement verify_static() before registering this mod")
