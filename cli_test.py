"""
Standalone CLI Client for Studio 5000 Live MCP Server.
Allows testing tools directly from PowerShell / Terminal without launching an AI harness.
"""

import argparse
import json

from studio5000_live_mcp.server import (
    read_routine,
    read_tag,
    test_edits,
    untest_edits,
    assemble_edits,
    set_active_project,
)


def main():
    parser = argparse.ArgumentParser(description="Studio 5000 Live CLI Tester")
    parser.add_argument("--project-path", "--acd-path", required=True, help="Path to an .ACD project or .L5X export")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # read-routine
    p_routine = subparsers.add_parser("read-routine", help="Read ladder logic of a routine")
    p_routine.add_argument("--program", required=True, help="Program name (e.g. Sonic_Mixing_Skid)")
    p_routine.add_argument("--routine", required=True, help="Routine name (e.g. MainRoutine)")

    # read-tag
    p_tag = subparsers.add_parser("read-tag", help="Read a live tag value or offline tag definition")
    p_tag.add_argument("--tag", required=True, help="Tag name")
    p_tag.add_argument("--program", default=None, help="Program name (optional)")

    # test-edits
    p_test = subparsers.add_parser("test-edits", help="Check the server response for the unavailable test operation")
    p_test.add_argument("--program", default="MainProgram")
    p_test.add_argument("--routine", default="MainRoutine")

    # untest-edits
    p_untest = subparsers.add_parser("untest-edits", help="Check the server response for the unavailable untest operation")
    p_untest.add_argument("--program", default="MainProgram")
    p_untest.add_argument("--routine", default="MainRoutine")

    # assemble-edits
    p_assemble = subparsers.add_parser("assemble-edits", help="Check the confirmation guard and assembly availability")
    p_assemble.add_argument("--program", default="MainProgram")
    p_assemble.add_argument("--routine", default="MainRoutine")
    p_assemble.add_argument("--confirm", action="store_true", help="Explicit human confirmation flag")

    args = parser.parse_args()

    project = set_active_project(args.project_path)
    if project["status"] != "success":
        print(json.dumps(project, indent=2))
        return 1

    if args.command == "read-routine":
        res = read_routine(args.program, args.routine)

    elif args.command == "read-tag":
        res = read_tag(args.tag, args.program)

    elif args.command == "test-edits":
        res = test_edits(args.program, args.routine)

    elif args.command == "untest-edits":
        res = untest_edits(args.program, args.routine)

    elif args.command == "assemble-edits":
        res = assemble_edits(args.program, args.routine, confirmed=args.confirm)
    print(json.dumps(res, indent=2))
    return int("error" in res)


if __name__ == "__main__":
    raise SystemExit(main())
