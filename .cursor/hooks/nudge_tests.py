#!/usr/bin/env python3
"""One-shot stop follow-up: run project tests if code changed and tests did not."""

from __future__ import annotations

import json
import sys

from hooklib import emit, read_payload

FOLLOWUP = (
    "If you edited application or test code this turn and did not already run "
    "the project's test command, run it now (prefer the focused test file, then "
    "the repo test script). If tests already passed or you only changed docs, "
    "do not run anything else."
)


def main() -> int:
    try:
        payload = read_payload()
        status = str(payload.get("status") or "")
        loop_count = payload.get("loop_count") or 0
        if status != "completed":
            emit({})
            return 0
        if int(loop_count) > 0:
            emit({})
            return 0
        emit({"followup_message": FOLLOWUP})
        return 0
    except Exception:
        print("{}", file=sys.stdout)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
