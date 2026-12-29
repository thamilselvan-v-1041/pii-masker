"""High-level mask / unmask of a whole file, with leak check."""

from __future__ import annotations

import time

from . import tokens as tk
from .detect import Detector, Settings
from .detect.names import file_name_hints, hint_leaks
from .formats import handler_for
from .masker import MaskTransformer, UnmaskTransformer, leak_scan
from .vault import Vault


def mask_file(data: bytes, filename: str, vault: Vault, settings: Settings, deny=None, allow=None) -> tuple[bytes, dict]:
    t0 = time.time()
    h = handler_for(filename)
    tr = MaskTransformer(vault, Detector(settings, deny=deny, allow=allow))
    tr.filename_hints = file_name_hints(filename)
    res = h.process(data, tr, settings)
    vault.save()
    # Leak check on the finished file, every text location (not just what we edited).
    blob = h.all_text(res.data) if hasattr(h, "all_text") else h.extract_text(res.data)
    leaks = leak_scan(vault, blob)
    # the person a file is named after must not still be named in it (a missed name fails the check)
    leaks = sorted(set(leaks) | set(hint_leaks(blob, tr.filename_hints)))
    report = {
        "mode": "mask",
        "format": h.label,
        "seconds": round(time.time() - t0, 2),
        "warnings": res.warnings,
        "leak_check": {"passed": not leaks, "values_found": leaks},
        **tr.stats.as_dict(),
    }
    return res.data, report


def unmask_file(data: bytes, filename: str, vault: Vault, settings: Settings, both: bool = False) -> tuple[bytes, dict]:
    t0 = time.time()
    h = handler_for(filename)
    tr = UnmaskTransformer(vault, both=both)
    res = h.process(data, tr, settings)
    blob = h.all_text(res.data) if hasattr(h, "all_text") else h.extract_text(res.data)
    leftover = sorted(set(tk.find_all(blob, {t for t in vault.tokens if not tk.is_legacy(t)})))
    report = {
        "mode": "unmask",
        "format": h.label,
        "seconds": round(time.time() - t0, 2),
        "warnings": res.warnings,
        "leftover_tokens": leftover[:100],
        **tr.stats.as_dict(),
    }
    return res.data, report
