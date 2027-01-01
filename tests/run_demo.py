#!/usr/bin/env python3
"""One-click offline Smart Garden Safety FSM & Fault-Injection Demo CLI.

Runs all 6 core safety & automation scenarios in <1 second without any MQTT
broker, Wi-Fi, or third-party dependencies, and renders a zero-CDN offline
HTML+SVG timeline replay report ready for live demonstration.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from garden_safety_sim import run_full_demo_scenarios  # noqa: E402
from render_timeline_report import render_timeline_html  # noqa: E402


def _print_console_summary(report: dict) -> None:
    scenarios = report["scenarios"]
    faults = report["fault_checks"]
    suppressed = report["suppressed_commands"]
    energy = report["energy_demo"]

    print("=" * 88)
    print("garden · Smart Garden Offline Safety FSM & Fault-Injection Demo")
    print("=" * 88)
    for s in scenarios:
        tag = "PASS" if s["passed"] else "FAIL"
        print(f"  [{tag}] {s['id']:<24} {s['title']}")
        print(f"         -> {s['summary']}")
    print("-" * 88)
    print(f"Fire Interlock Suppressed Commands : {len(suppressed)}")
    print(
        f"Fault Injection Cases Quarantined  : "
        f"{sum(1 for f in faults if f['rejected_safely'])}/{len(faults)}"
    )
    print(
        f"Energy Estimation (1x real-time)   : {energy['total_kwh']:.6f} kWh "
        f"[methodology={energy['methodology']}, metering_grade={energy['metering_grade']}]"
    )
    print("=" * 88)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Smart Garden offline safety FSM & fault-injection replay"
    )
    parser.add_argument(
        "--html-out",
        type=Path,
        default=None,
        help="Write zero-CDN offline HTML+SVG timeline replay report to this path",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Write structured JSON replay summary to this path",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress console summary output",
    )
    args = parser.parse_args(argv)

    report = run_full_demo_scenarios()
    if not args.quiet:
        _print_console_summary(report)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )

    if args.html_out is not None:
        args.html_out.parent.mkdir(parents=True, exist_ok=True)
        html_text = render_timeline_html(report)
        args.html_out.write_text(html_text, encoding="utf-8")
        if not args.quiet:
            print(f"Offline HTML+SVG timeline report written to: {args.html_out}")

    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
