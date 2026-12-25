#!/usr/bin/env python3
"""BillSahi — reconstructed regression cases.

    python scripts/run_nepra_eval.py

Checks that the rules flag what we expect on cases the team RECONSTRUCTED from
patterns in NEPRA's published findings (see backend/app/data/nepra_cases.py).
They are not NEPRA decisions, so the result is not NEPRA agreement or validation.
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))

from app.data.nepra_cases import NEPRA_CASES  # noqa: E402
from app.rules.engine import audit  # noqa: E402
from app.schemas import CheckStatus  # noqa: E402


def main() -> int:
    print("=" * 96)
    print("BillSahi — reconstructed regression cases (not NEPRA decisions)")
    print("=" * 96)
    agreed = 0
    rows = []
    for case in NEPRA_CASES:
        report = audit(case.bill)
        flagged = {c.id for c in report.checks if c.status == CheckStatus.FAIL}
        if case.expect_no_violation:
            ok = not flagged
            expected_text = "(none — control case)"
        else:
            ok = set(case.expected_violations).issubset(flagged)
            expected_text = ", ".join(case.expected_violations)
        agreed += 1 if ok else 0
        rows.append((case, report, flagged, ok, expected_text))

    for case, report, flagged, ok, expected_text in rows:
        mark = "OK    " if ok else "MISS  "
        print(f"\n[{mark}] {case.case_id}  {case.title}")
        print(f"          pattern     : {case.nepra_finding[:150]}...")
        print(f"          source      : {case.source}")
        print(f"          expected    : {expected_text}")
        print(f"          BillSahi    : {', '.join(sorted(flagged)) or '(no violation flagged)'}")
        print(f"          overcharge  : Rs {report.overcharge.total_pkr:,.0f}")

    total = len(NEPRA_CASES)
    print("\n" + "=" * 96)
    print(f"The rules gave the expected result in {agreed} of {total} reconstructed cases.")
    print("=" * 96)
    print(
        "\nRead this honestly:\n"
        "  * the team reconstructed these cases, so this only shows that our rules behave as intended;\n"
        "  * NEPRA has not validated or agreed with these results;\n"
        "  * testing against actual published NEPRA decisions is planned, not done."
    )
    return 0 if agreed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
