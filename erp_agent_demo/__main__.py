"""Command line entry point: python -m erp_agent_demo"""

from __future__ import annotations

import argparse
from pathlib import Path

from .audit import verify_file
from .llm import build_model
from .runner import run

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AI agent on a simulated ERP: own role, external audit log, "
        "idempotent writes and cost per call."
    )
    parser.add_argument("--provider", choices=["mock", "anthropic"], default="mock",
                        help="mock runs offline (default); anthropic calls the Claude API")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "sample")
    parser.add_argument("--audit-log", type=Path, default=Path("out") / "audit_log.jsonl",
                        help="where to write the audit log (replaced on every run)")
    parser.add_argument("--verify", type=Path, metavar="LOG",
                        help="only check the hash chain of an existing audit log")
    args = parser.parse_args(argv)

    if args.verify:
        ok, message = verify_file(args.verify)
        print(f"{args.verify}: {message}")
        return 0 if ok else 1

    if args.audit_log.exists():
        args.audit_log.unlink()
    report_path = args.audit_log.with_name("auditor_report.csv")
    run(args.data, args.audit_log, build_model(args.provider), report_path=report_path)
    print(f"\nAudit log written to {args.audit_log}")
    print(f"Auditor report written to {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
