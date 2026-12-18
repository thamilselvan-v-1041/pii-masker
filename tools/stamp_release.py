"""Write the release time of a download into README.md's Downloads table (Released column).

    python tools/stamp_release.py mac        # after building releases/PII-Masker.dmg
    python tools/stamp_release.py windows    # after building releases/PII-Masker-Setup.exe

Times are India Standard Time (UTC+05:30), the same on every build machine.
"""

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROWS = {"mac": "PII-Masker.dmg", "windows": "PII-Masker-Setup.exe"}
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def stamp(which: str, when: datetime | None = None) -> None:
    readme = Path(__file__).resolve().parent.parent / "README.md"
    text = readme.read_bytes().decode("utf-8")
    t = (when or datetime.now(IST)).astimezone(IST)
    value = t.strftime("%d %b %Y, %I:%M %p IST").lstrip("0")
    name = re.escape(ROWS[which])
    # | OS cell | [**name**](link) | released |
    row = re.compile(rf"^(\|[^\n|]*\|\s*\[\*\*{name}\*\*\]\([^)\n]*\)\s*\|)[^\n|]*\|[ \t]*(\r?)$", re.M)
    new, n = row.subn(lambda m: f"{m.group(1)} {value} |{m.group(2)}", text)
    if n != 1:
        sys.exit(f"README.md: no Downloads row for {ROWS[which]} with a Released column")
    readme.write_bytes(new.encode("utf-8"))  # line endings kept as they are
    print(f"README.md: {ROWS[which]} released {value}")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ROWS:
        sys.exit("usage: stamp_release.py mac|windows [ISO time]")
    stamp(sys.argv[1], datetime.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else None)
