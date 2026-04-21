from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="One-click entry for the Guizhou tourism dashboard pipeline.")
    parser.add_argument("--scrape-only", action="store_true", help="Only run the live Ctrip review scraper.")
    parser.add_argument("--build-only", action="store_true", help="Only rebuild JSON and processed outputs from existing raw data.")
    parser.add_argument("--targets", help="Optional override for the scraper target CSV path.")
    parser.add_argument("--max-comments-per-spot", type=int, help="Override the scraper comment cap per scenic spot.")
    parser.add_argument("--request-interval", type=float, help="Override the scraper request interval in seconds.")
    parser.add_argument("--retry-count", type=int, help="Override the scraper retry count.")
    parser.add_argument("--retry-backoff", type=float, help="Override the scraper retry backoff factor.")
    return parser.parse_args()


def run_step(title: str, command: list[str]) -> None:
    print(f"\n[{title}] {' '.join(command)}")
    subprocess.run(command, cwd=ROOT, check=True)


def build_scrape_command(args: argparse.Namespace) -> list[str]:
    command = [sys.executable, "scripts/scrape_ctrip_reviews.py"]
    if args.targets:
        command.extend(["--targets", args.targets])
    if args.max_comments_per_spot is not None:
        command.extend(["--max-comments-per-spot", str(args.max_comments_per_spot)])
    if args.request_interval is not None:
        command.extend(["--request-interval", str(args.request_interval)])
    if args.retry_count is not None:
        command.extend(["--retry-count", str(args.retry_count)])
    if args.retry_backoff is not None:
        command.extend(["--retry-backoff", str(args.retry_backoff)])
    return command


def main() -> None:
    args = parse_args()
    if args.scrape_only and args.build_only:
        raise SystemExit("--scrape-only and --build-only cannot be used together.")

    if not args.build_only:
        run_step("Step 1/2 Scrape Reviews", build_scrape_command(args))

    if not args.scrape_only:
        run_step("Step 2/2 Build Dashboard Data", [sys.executable, "scripts/build_dashboard_data.py"])

    print("\nPipeline completed successfully.")


if __name__ == "__main__":
    main()
