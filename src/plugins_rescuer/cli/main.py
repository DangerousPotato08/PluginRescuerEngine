from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from plugins_rescuer.pipeline import JobOptions, run_job
from plugins_rescuer.report import exit_code_for_report
from plugins_rescuer.versioning import validate_version_pair


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plugins-rescuer",
        description=(
            "Upgrade an old Minecraft server plugin to run on a newer Paper server version."
        ),
    )
    parser.add_argument(
        "--platform",
        required=True,
        choices=["bukkit", "spigot", "paper"],
        help="Platform the plugin was written for (bukkit, spigot, or paper).",
    )
    parser.add_argument(
        "--from",
        dest="source_version",
        required=True,
        help="Minecraft version the plugin was written for (e.g. 1.12.2). Minimum: 1.12.2.",
    )
    parser.add_argument(
        "--to",
        dest="target_version",
        required=True,
        help=(
            "Target Minecraft version (e.g. 26.1.2). Must be newer than --from "
            "and have a Paper API."
        ),
    )
    parser.add_argument(
        "project_path",
        help="Path to the plugin project directory to upgrade.",
    )
    parser.add_argument(
        "--work-dir",
        dest="work_dir",
        default=None,
        help="Directory for the converted copy (default: <project>_rescued next to project).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        validate_version_pair(args.source_version, args.target_version)
    except ValueError as exc:
        parser.error(str(exc))

    options = JobOptions(
        platform=args.platform,
        source_version=args.source_version,
        target_version=args.target_version,
        project_path=args.project_path,
        work_dir=args.work_dir,
    )
    try:
        report = run_job(options)
    except (ValueError, FileNotFoundError, NotADirectoryError, FileExistsError) as exc:
        parser.error(str(exc))
    json.dump(report, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return exit_code_for_report(report)



if __name__ == "__main__":
    raise SystemExit(main())
