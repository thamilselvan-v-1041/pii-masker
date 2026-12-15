"""Unpack uploaded ZIP files into the individual files to mask (safely).

Guards: no path traversal (only the base name is used), nested ZIPs one level deep, limits on the number of
files and total unpacked size, and a compression-ratio check against zip bombs. Anything that cannot be
masked is reported back with a reason instead of being silently skipped.
"""

from __future__ import annotations

import io
import os
import zipfile

from .formats import SUPPORTED

MAX_FILES = 1000
MAX_TOTAL = 2 * 1024 * 1024 * 1024  # 2 GB unpacked
MAX_RATIO = 250


def _ext(name: str) -> str:
    return os.path.splitext(name)[1].lower()


def expand(filename: str, data: bytes, depth: int = 0) -> tuple[list[dict], list[dict]]:
    """Returns (files, failed). files: {name, source, data}; failed: {name, source, error}."""
    if _ext(filename) != ".zip":
        return [{"name": filename, "source": None, "data": data}], []
    files: list[dict] = []
    failed: list[dict] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError):
        return [], [{"name": filename, "source": None, "error": "Not a valid ZIP file."}]
    total = 0
    for info in infos:
        inner = info.filename.replace("\\", "/")
        base = os.path.basename(inner.rstrip("/"))
        if info.is_dir() or not base or inner.startswith("__MACOSX/") or base.startswith((".", "~$")):
            continue
        label = f"{filename} › {inner}"
        if len(files) + len(failed) >= MAX_FILES:
            failed.append({"name": base, "source": label, "error": f"ZIP has more than {MAX_FILES} files; the rest were not processed."})
            break
        if info.flag_bits & 0x1:
            failed.append({"name": base, "source": label, "error": "Password-protected file. Unzip it yourself and upload the file."})
            continue
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO and info.file_size > 50 * 1024 * 1024:
            failed.append({"name": base, "source": label, "error": "Suspicious compression ratio (possible zip bomb); skipped."})
            continue
        total += info.file_size
        if total > MAX_TOTAL:
            failed.append({"name": base, "source": label, "error": "ZIP is larger than 2 GB when unpacked; the rest were not processed."})
            break
        ext = _ext(base)
        if ext == ".zip":
            if depth >= 1:
                failed.append({"name": base, "source": label, "error": "ZIP nested more than two levels deep."})
                continue
            sub_files, sub_failed = expand(base, zf.read(info), depth + 1)
            for x in sub_files + sub_failed:
                x["source"] = f"{filename} › {x['source'] or x['name']}"
            files += sub_files
            failed += sub_failed
            continue
        if ext not in SUPPORTED:
            failed.append({"name": base, "source": label, "error": f"Unsupported file type ({ext or 'no extension'})."})
            continue
        try:
            files.append({"name": base, "source": label, "data": zf.read(info)})
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as e:
            failed.append({"name": base, "source": label, "error": f"Could not read it from the ZIP ({e})."})
    if not files and not failed:
        failed.append({"name": filename, "source": None, "error": "The ZIP is empty."})
    return files, failed
