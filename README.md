# Tabular Doctor

A small, dependency-free Python CLI to inspect CSV/TSV files before importing
them into spreadsheets, scripts, or data pipelines. Handles UTF-8 and
UTF-16/32 BOMs, detects common delimiters, reports structural issues, and
creates new UTF-8 files without overwriting the source or existing outputs.

## Install

Python 3.9 or newer.

```bash
git clone https://github.com/yipingzhang169-sudo/tabular-doctor.git
cd tabular-doctor
python -m pip install .
```

Alternatively, run without installing (from the repository root):
`PYTHONPATH=src python -m tabular_doctor --help` (POSIX shell).

## Inspect

```bash
tabular-doctor inspect survey.csv
tabular-doctor inspect report.tsv --json
tabular-doctor inspect legacy.csv --encoding gb18030 --delimiter comma
tabular-doctor inspect rows.csv --no-header --max-issues 5
```

For a file with these records:

```csv
id,name,name
1,Mei,Chen
2,Lin
```

The tool reports 3 records, 2 data rows, 3 expected columns, one duplicate
header and one uneven row. JSON includes encoding, BOM, delimiter detection
method, issue counts, and example record/column locations for scripting.

- Header mode: first nonblank record defines column count and header names.
  Duplicate header comparisons are exact and case-sensitive; whitespace-only
  headers are reported as blank.
- `--no-header`: first nonblank record instead defines data width.
- Fully empty records are reported separately; a one-column empty quoted
  field is not a blank record. Physical line numbers can differ from record
  numbers when a quoted field spans lines.
- Empty tables and NUL-containing records are reported.
- A malformed CSV quote or undecodable input encountered by the parser is an
  operational error, not a best-effort salvage.

## Normalize to a NEW file

```bash
tabular-doctor normalize utf16.tsv clean.tsv
tabular-doctor normalize semicolon.csv clean.csv --delimiter semicolon --output-delimiter comma
```

Output is UTF-8 without BOM, using standard CSV quotes and CRLF record endings.
The logical field values, blank records and uneven rows are preserved; quoting
and record endings may change. Embedded newline characters within cells remain
intact. Normalization is format conversion, not data correction; inspect first
to identify structural problems. The destination must not already exist.
The input is strictly decoded and fully parsed before the destination is created.

## Automation

| Exit | Meaning |
|---|---|
| 0 | Inspection found no issues, or normalization succeeded |
| 1 | Inspection completed with one or more reported issues |
| 2 | Bad arguments, encoding/parse, or I/O error |

With `--json`, inspection and normalization successes/diagnostic findings go
to stdout; operational errors are JSON objects on stderr (argument syntax errors
use argparse's usual stderr format).

Detection is a heuristic: UTF-8 is the default; a BOM identifies UTF-8,
UTF-16 or UTF-32 byte order. BOM-less wide encodings are guessed only from
strong periodic NUL patterns in an ASCII-heavy sample. No universal legacy
encoding detection is attempted. Use `--encoding` for other data. Separators
are sampled from comma, tab, semicolon, and pipe; use `--delimiter` to resolve
ambiguity or specify another single-character separator. The quote character is
a double quote. The default maximum field size is 1,048,576 characters and can
be changed with `--field-limit`. File content is processed as a stream;
normalization needs temporary disk space for the output. No formula escaping,
spreadsheet security sanitization, or schema/type validation is performed.

## 中文说明

Tabular Doctor 是用于检查 CSV / TSV 表格文件的本地命令行工具，无运行时第三方依赖。
可识别 Unicode BOM、推测常见分隔符，发现重复表头、空表头、列数不一致、空记录和 NUL 字符。
适合在 Excel 导入、批量处理或数据分析前做基础检查。

```bash
tabular-doctor inspect 数据.csv --json
tabular-doctor inspect 旧数据.csv --encoding gb18030
tabular-doctor normalize 数据.tsv 新数据.csv --output-delimiter comma
```

转换不会覆盖原文件或已有目标文件，并保留逻辑单元格内容，包括空记录和不规则列；
只统一编码、必要的引号和记录换行。自动识别不是万能的；对于无 BOM 的编码和混用分隔符，
可用 `--encoding`、`--delimiter` 明确指定。返回码 0 为成功或无问题，1 为检查发现问题，
2 为读取、解析或参数错误。

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

MIT licensed. Contributions and reproducible bug reports are welcome.
