"""Core detection, validation, and normalization logic."""
from __future__ import annotations

import codecs
import csv
import io
import os
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

SAMPLE_BYTES = 65_536
SAMPLE_CHARS = 65_536
DETECT_ROWS = 40

BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32-le", "UTF-32 LE"),
    (codecs.BOM_UTF32_BE, "utf-32-be", "UTF-32 BE"),
    (codecs.BOM_UTF8, "utf-8", "UTF-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le", "UTF-16 LE"),
    (codecs.BOM_UTF16_BE, "utf-16-be", "UTF-16 BE"),
)


@dataclass(frozen=True)
class Encoding:
    codec: str
    bom: Optional[str]
    skip: int
    basis: str


def detect_encoding(sample: bytes, explicit: Optional[str] = None) -> Encoding:
    bom = next((entry for entry in BOMS if sample.startswith(entry[0])), None)
    if explicit:
        codec = codecs.lookup(explicit).name
        # Generic UTF-16/32 need their BOM to choose byte order. Explicit
        # endian-specific codecs consume matching BOMs just as auto mode does.
        if bom:
            marker, detected, label = bom
            if codec == detected or (
                codec == "utf-8-sig" and detected == "utf-8"
            ) or (
                codec in ("utf-16", "utf-32") and detected.startswith(codec + "-")
            ):
                return Encoding(detected, label, len(marker), "explicit")
        if codec in ("utf-16", "utf-32"):
            raise ValueError(f"{codec} requires a matching BOM; specify byte order explicitly")
        return Encoding(codec, bom[2] if bom else None, 0, "explicit")
    if bom:
        marker, codec, label = bom
        return Encoding(codec, label, len(marker), "bom")
    # Only guess BOM-less wide encodings when an ASCII-heavy sample has
    # strong periodic NUL patterns. Non-ASCII-heavy inputs need --encoding.
    if len(sample) >= 8:
        groups = [sample[i::4] for i in range(4)]
        ratios = [g.count(0) / len(g) for g in groups]
        for codec, data, zeros in (
            ("utf-32-le", 0, (1, 2, 3)),
            ("utf-32-be", 3, (0, 1, 2)),
        ):
            if ratios[data] < 0.2 and all(ratios[i] > 0.8 for i in zeros):
                return Encoding(codec, None, 0, "nul-pattern-heuristic")
        pairs = [sample[i::2] for i in range(2)]
        ratios = [g.count(0) / len(g) for g in pairs]
        if ratios[0] < 0.2 and ratios[1] > 0.6:
            return Encoding("utf-16-le", None, 0, "nul-pattern-heuristic")
        if ratios[1] < 0.2 and ratios[0] > 0.6:
            return Encoding("utf-16-be", None, 0, "nul-pattern-heuristic")
    return Encoding("utf-8", None, 0, "utf-8-default")


def read_text(path: Path, encoding: Encoding) -> io.TextIOWrapper:
    raw = path.open("rb")
    try:
        raw.seek(encoding.skip)
        return io.TextIOWrapper(raw, encoding=encoding.codec, newline="", errors="strict")
    except BaseException:
        raw.close()
        raise


def _csv_accepts_nul() -> bool:
    """Python's csv reader first accepted NUL characters in Python 3.11."""
    try:
        next(csv.reader(["\x00"]))
    except csv.Error:
        return False
    return True


_CSV_ACCEPTS_NUL = _csv_accepts_nul()


class _RestoredRows:
    """Restore one-to-one NUL substitutions without changing line counts."""

    def __init__(self, reader, sentinel):
        self.reader = reader
        self.sentinel = sentinel

    @property
    def line_num(self):
        return self.reader.line_num

    def __iter__(self):
        return self

    def __next__(self):
        return [field.replace(self.sentinel, "\x00") for field in next(self.reader)]


def _csv_reader(stream, delimiter):
    """Keep strict CSV semantics on legacy Python without losing NULs.

    Prescan the seekable text stream only when its native reader rejects
    NUL. Replace each NUL with a single unused, non-syntax code point,
    then restore it in the parsed fields. One-to-one substitution preserves
    field-size limits, quoting, and record/physical-line positions.
    """
    if _CSV_ACCEPTS_NUL:
        return csv.reader(stream, delimiter=delimiter, strict=True)

    position = stream.tell()
    candidates = {chr(i) for i in range(0xD800, 0xF900)}
    candidates.discard(delimiter)
    has_nul = False
    for chunk in iter(lambda: stream.read(SAMPLE_CHARS), ""):
        has_nul = has_nul or "\x00" in chunk
        candidates.difference_update(chunk)
    stream.seek(position)
    if not has_nul:
        return csv.reader(stream, delimiter=delimiter, strict=True)
    if not candidates:
        raise ValueError("cannot safely parse NULs: no unused compatibility character")

    sentinel = min(candidates)

    def escaped_lines():
        for line in stream:
            # Fail safely if the file changed since the prescan.
            if sentinel in line:
                raise ValueError("input changed during NUL compatibility scan")
            yield line.replace("\x00", sentinel)

    return _RestoredRows(csv.reader(escaped_lines(), delimiter=delimiter, strict=True), sentinel)


def detect_delimiter(sample: str, truncated: bool, extension: str) -> tuple[str, str]:
    preferred = "\t" if extension.lower() == ".tsv" else ","
    candidates = [preferred] + [c for c in [",", "\t", ";", "|"] if c != preferred]
    best = None
    winner = preferred
    for delimiter in candidates:
        reader = _csv_reader(io.StringIO(sample, newline=""), delimiter)
        widths = []
        try:
            for row in reader:
                if row:
                    widths.append(len(row))
                if len(widths) >= DETECT_ROWS:
                    break
        except csv.Error:
            # A bounded sample may end inside a quoted field. Retain
            # preceding complete records; full validation occurs later.
            pass
        else:
            if truncated and widths:
                widths.pop()
        if not widths:
            continue
        counts = Counter(w for w in widths if w > 1)
        if not counts:
            continue
        width, occurrences = max(counts.items(), key=lambda item: (item[1], item[0]))
        # Prefer consistently multicolumn records, then coverage, then width.
        score = (occurrences / len(widths), occurrences, width)
        if best is None or score > best:
            best, winner = score, delimiter
    return winner, "sample-heuristic" if best is not None else "extension-default"


def validate_delimiter(delimiter: str) -> str:
    aliases = {"tab": "\t", r"\t": "\t", "comma": ",", "semicolon": ";", "pipe": "|"}
    delimiter = aliases.get(delimiter, delimiter)
    if len(delimiter) != 1 or delimiter in ('"', "\r", "\n", "\x00"):
        raise ValueError("delimiter must be one character (not quote, newline or NUL)")
    return delimiter


def detect_file(path: Path, explicit_encoding: Optional[str], delimiter: Optional[str]):
    with path.open("rb") as raw:
        encoding = detect_encoding(raw.read(SAMPLE_BYTES), explicit_encoding)
    if delimiter is not None:
        return encoding, validate_delimiter(delimiter), "explicit"
    with read_text(path, encoding) as stream:
        sample = stream.read(SAMPLE_CHARS + 1)
    detected, basis = detect_delimiter(sample[:SAMPLE_CHARS], len(sample) > SAMPLE_CHARS, path.suffix)
    return encoding, detected, basis


def inspect_file(path: Path, *, encoding: Optional[str] = None,
                 delimiter: Optional[str] = None, header: bool = True,
                 max_issues: int = 20) -> dict:
    enc, delim, dialect_basis = detect_file(path, encoding, delimiter)
    findings = Counter()
    examples: List[dict] = []
    rows = blank = data_rows = 0
    expected = None
    header_seen = False

    def add(kind, **details):
        findings[kind] += 1
        if len(examples) < max_issues:
            examples.append({"kind": kind, **details})

    with read_text(path, enc) as stream:
        reader = _csv_reader(stream, delim)
        for row in reader:
            rows += 1
            line = reader.line_num
            if not row:
                blank += 1
                add("blank_record", record=rows, physical_line_end=line)
                continue
            # Flag embedded NUL rather than silently misclassifying binary
            # data or a wrongly guessed encoding as a delimited table.
            if any("\x00" in cell for cell in row):
                add("nul_character", record=rows, physical_line_end=line)
            if expected is None:
                expected = len(row)
                if header:
                    header_seen = True
                    seen = set()
                    for i, cell in enumerate(row, 1):
                        if not cell.strip():
                            add("blank_header", record=rows, column=i)
                        if cell in seen:
                            add("duplicate_header", record=rows, column=i, name=cell)
                        seen.add(cell)
                    continue
            data_rows += 1
            if len(row) != expected:
                add("uneven_row", record=rows, physical_line_end=line,
                    expected=expected, actual=len(row))
    if expected is None:
        add("empty_table")
    return {
        "path": str(path),
        "encoding": enc.codec,
        "encoding_basis": enc.basis,
        "bom": enc.bom,
        "delimiter": delim,
        "delimiter_basis": dialect_basis,
        "header": header_seen,
        "records": rows,
        "data_rows": data_rows,
        "blank_records": blank,
        "expected_columns": expected,
        "issue_count": sum(findings.values()),
        "issues": dict(sorted(findings.items())),
        "examples": examples,
        "examples_omitted": sum(findings.values()) - len(examples),
    }


def normalize_file(source: Path, target: Path, *, encoding: Optional[str] = None,
                   delimiter: Optional[str] = None, output_delimiter: Optional[str] = None) -> dict:
    """Create a new UTF-8 table, preserving logical records and cells.

    Complete parsing into an anonymous temporary file before creating the
    destination, so decode/parse failures never leave a partial destination.
    Exclusive creation protects pre-existing paths, including the source.
    """
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"output already exists: {target}")
    enc, delim, _ = detect_file(source, encoding, delimiter)
    out_delim = validate_delimiter(output_delimiter) if output_delimiter is not None else delim
    rows = 0
    with tempfile.TemporaryFile(mode="w+b") as staging:
        output = io.TextIOWrapper(staging, encoding="utf-8", newline="")
        try:
            # QUOTE_MINIMAL quotes fields containing CR or LF when the
            # designated terminator contains both; using only LF can lose
            # an embedded CR on reread. Choose canonical CRLF deliberately.
            writer = csv.writer(output, delimiter=out_delim, lineterminator="\r\n")
            with read_text(source, enc) as stream:
                reader = _csv_reader(stream, delim)
                for row in reader:
                    writer.writerow(row)
                    rows += 1
            output.flush()
        finally:
            # Detach to keep staging alive outside this text wrapper.
            output.detach()
        staging.seek(0)
        try:
            destination = target.open("xb")
        except FileExistsError:
            raise FileExistsError(f"output already exists: {target}") from None
        identity = None
        try:
            with destination:
                identity = os.fstat(destination.fileno())
                shutil.copyfileobj(staging, destination)
        except BaseException:
            # Never remove a replaced path while cleaning up a failed write.
            try:
                if identity is not None and os.path.samestat(identity, target.lstat()):
                    target.unlink()
            except OSError:
                pass
            raise
    return {"source": str(source), "output": str(target), "encoding": "utf-8",
            "delimiter": out_delim, "records": rows}
