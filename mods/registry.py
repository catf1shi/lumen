#!/usr/bin/env python3
"""mods/registry.py -- Central feature registry, standard Mod contract, and N-way conflict checker.

Every firmware feature patch MUST:
  1. Live in its own subpackage `mods/<feature_name>/`
  2. Implement the `FirmwareMod` interface (`apply`, `verify_static`, `qemu_checks`)
  3. Register itself in `get_registered_mods()` below
  4. Compose with ZERO byte conflicts against all previously registered mods, and pass
     every registered mod's `verify_static()` on the merged multi-feature image.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple


class ModConflictError(RuntimeError):
    """Raised when two or more firmware mods modify the same byte in a partition."""


class ModVerifyError(RuntimeError):
    """Raised when a mod's post-merge static regression assertion fails."""


@dataclass(frozen=True)
class ModContext:
    """Read-only stock inputs passed to each mod's `apply()` method."""
    stock_parts: Dict[str, bytes]
    dec_s1m2e: Path | None = None


class FirmwareMod:
    """Base contract for all S5M2 V3.7 firmware feature mods."""
    name: str = ""
    aliases: Tuple[str, ...] = ()
    summary: str = ""
    partitions: Tuple[str, ...] = ()
    qemu_checks: Tuple[str, ...] = ()

    def apply(self, ctx: ModContext) -> Dict[str, bytes]:
        """Return `{part_key: modified_bytes}` computed independently on `ctx.stock_parts`.

        Only return partitions actually modified by this feature.
        """
        raise NotImplementedError

    def verify_static(self, merged: Dict[str, bytes], stock: Dict[str, bytes]) -> None:
        """Assert ALL critical invariants of this feature inside the final merged multi-feature image.

        Raise `ModVerifyError` (or AssertionError) if any invariant is broken or overwritten.
        """
        raise NotImplementedError


def compose_mods(
    stock_parts: Dict[str, bytes],
    mod_outputs: Sequence[Tuple[str, Dict[str, bytes]]],
) -> Tuple[Dict[str, bytes], Dict[str, Dict[str, int]]]:
    """Merge independent per-mod partition outputs onto `stock_parts`, asserting ZERO byte overlap.

    Returns `(merged_parts, stats)` where `stats[part_key][mod_name] = changed_byte_count`.
    """
    merged: Dict[str, bytes] = dict(stock_parts)
    stats: Dict[str, Dict[str, int]] = {}

    touched_keys = []
    for _, parts in mod_outputs:
        for k in parts:
            if k not in touched_keys:
                touched_keys.append(k)

    for part_key in touched_keys:
        if part_key not in stock_parts:
            raise KeyError(f"Unknown partition key '{part_key}' (not in stock_parts)")
        stock = stock_parts[part_key]
        active = [(mname, parts[part_key]) for mname, parts in mod_outputs if part_key in parts]
        for mname, buf in active:
            if len(buf) != len(stock):
                raise ValueError(f"{part_key}: mod '{mname}' length {len(buf)} != stock {len(stock)}")

        out = bytearray(stock)
        part_stats: Dict[str, int] = {mname: 0 for mname, _ in active}
        chunk_size = 65536

        for base in range(0, len(stock), chunk_size):
            s_ch = stock[base : base + chunk_size]
            changed_in_chunk = [
                (mname, buf[base : base + chunk_size])
                for mname, buf in active
                if buf[base : base + chunk_size] != s_ch
            ]
            if not changed_in_chunk:
                continue
            if len(changed_in_chunk) == 1:
                mname, m_ch = changed_in_chunk[0]
                out[base : base + len(s_ch)] = m_ch
                part_stats[mname] += sum(1 for a, b in zip(s_ch, m_ch) if a != b)
                continue

            # Multiple mods modified bytes inside this 64 KiB chunk -- check byte-by-byte ownership.
            owners: Dict[int, Tuple[str, int]] = {}
            for mname, m_ch in changed_in_chunk:
                for i in range(len(s_ch)):
                    if m_ch[i] != s_ch[i]:
                        if i in owners:
                            prev_mod, prev_val = owners[i]
                            raise ModConflictError(
                                f"Byte conflict in {part_key} at {base + i:#x}: "
                                f"stock={s_ch[i]:02x}, '{prev_mod}'={prev_val:02x}, '{mname}'={m_ch[i]:02x}"
                            )
                        owners[i] = (mname, m_ch[i])
                        out[base + i] = m_ch[i]
                        part_stats[mname] += 1

        merged[part_key] = bytes(out)
        stats[part_key] = part_stats

    return merged, stats


def get_registered_mods() -> List[FirmwareMod]:
    """Return all registered firmware mods in canonical composition order."""
    from mods.sd_loader import SdLoaderMod

    return [
        SdLoaderMod(),
    ]


def resolve_mods(spec: str | Iterable[str] = "all") -> List[FirmwareMod]:
    """Resolve `--features all` or a comma-separated list of mod names/aliases."""
    all_mods = get_registered_mods()
    if isinstance(spec, str):
        tokens = [t.strip().lower() for t in spec.split(",") if t.strip()]
    else:
        tokens = [t.strip().lower() for t in spec if t.strip()]

    if not tokens or tokens == ["all"] or "all" in tokens:
        return list(all_mods)

    lookup: Dict[str, FirmwareMod] = {}
    for m in all_mods:
        lookup[m.name.lower()] = m
        for alias in m.aliases:
            lookup[alias.lower()] = m

    selected: List[FirmwareMod] = []
    seen = set()
    for tok in tokens:
        if tok not in lookup:
            valid = ", ".join(m.name for m in all_mods)
            raise ValueError(f"Unknown feature '{tok}'. Available: all, {valid}")
        mod = lookup[tok]
        if mod.name not in seen:
            selected.append(mod)
            seen.add(mod.name)
    return selected
