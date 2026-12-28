"""Command-line entry point for tabular-doctor."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from . import __version__
from .core import inspect_file, normalize_file


def nonnegative(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer") from None
    if number < 0 or number > sys.maxsize:
        raise argparse.ArgumentTypeError("must be between 0 and the platform maximum")
    return number


def positive(value: str) -> int:
    number = nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def shared(parser):
    parser.add_argument("--encoding", help="override input encoding (e.g. gb18030, utf-16-le)")
    parser.add_argument("--delimiter", help=r"override input separator (comma, tab, semicolon, pipe or a character)")
    parser.add_argument("--field-limit", type=positive, default=1024 * 1024,
                        help="maximum characters per field (default: 1048576)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")


def build_parser():
    parser = argparse.ArgumentParser(prog="tabular-doctor",
                                     description="Inspect CSV/TSV files and safely normalize them to UTF-8.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("inspect", help="detect format and report structural issues")
    check.add_argument("input", type=Path)
    shared(check)
    check.add_argument("--no-header", action="store_true", help="treat first nonblank row as data")
    check.add_argument("--max-issues", type=nonnegative, default=20, help="limit diagnostic examples, not total counts")
    convert = sub.add_parser("normalize", help="write UTF-8 to a new file; never overwrite")
    convert.add_argument("input", type=Path)
    convert.add_argument("output", type=Path)
    shared(convert)
    convert.add_argument("--output-delimiter", help="change separator in output (default: input separator)")
    return parser


def show_inspection(result):
    print(f"File: {result['path']}")
    print(f"Encoding: {result['encoding']} ({result['encoding_basis']}); BOM: {result['bom'] or 'none'}")
    print(f"Delimiter: {result['delimiter']!r} ({result['delimiter_basis']})")
    print(f"Records: {result['records']}; data rows: {result['data_rows']}; expected columns: {result['expected_columns']}")
    print(f"Issues: {result['issue_count']}")
    for kind, count in result["issues"].items():
        print(f"  {kind}: {count}")
    for example in result["examples"]:
        # ASCII escaping makes this display safe on legacy consoles, while
        # preserving exact header names in JSON representations.
        print(f"  - {json.dumps(example, ensure_ascii=True)}")
    if result["examples_omitted"]:
        print(f"  ... {result['examples_omitted']} additional examples omitted")


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        csv.field_size_limit(args.field_limit)
        if args.command == "inspect":
            result = inspect_file(args.input, encoding=args.encoding, delimiter=args.delimiter,
                                  header=not args.no_header, max_issues=args.max_issues)
            if args.json:
                print(json.dumps(result, ensure_ascii=True, indent=2))
            else:
                show_inspection(result)
            return 1 if result["issue_count"] else 0
        result = normalize_file(args.input, args.output, encoding=args.encoding,
                                delimiter=args.delimiter, output_delimiter=args.output_delimiter)
        if args.json:
            print(json.dumps(result, ensure_ascii=True, indent=2))
        else:
            print(f"Created {result['output']} ({result['records']} records, UTF-8, separator {result['delimiter']!r})")
        return 0
    except (OSError, UnicodeError, csv.Error, LookupError, ValueError, OverflowError) as exc:
        hint = ""
        if isinstance(exc, UnicodeError):
            hint = " Try --encoding with the actual input encoding."
        message = str(exc) + hint
        if args.json:
            print(json.dumps({"error": message}, ensure_ascii=True), file=sys.stderr)
        else:
            print(f"tabular-doctor: {message}", file=sys.stderr)
        return 2
