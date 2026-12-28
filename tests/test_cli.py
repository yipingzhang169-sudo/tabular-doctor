"""Integration tests exercise the actual CLI across a set of generated tables."""
import codecs
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        return subprocess.run(
            [sys.executable, "-m", "tabular_doctor", *map(str, args)],
            env=env, capture_output=True, text=True, encoding="utf-8", timeout=15)

    def make_file(self, name, payload):
        path = self.root / name
        path.write_bytes(payload)
        return path

    def report(self, path, *args, code=0):
        result = self.cli("inspect", path, "--json", *args)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def read_rows(self, path, delimiter=","):
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.reader(stream, delimiter=delimiter, strict=True))

    def test_utf8_ascii_and_csv_detection(self):
        path = self.make_file("sample.data", b"a,b\n1,2\n3,4\n")
        info = self.report(path)
        self.assertEqual(info["encoding"], "utf-8")
        self.assertEqual(info["delimiter"], ",")
        self.assertEqual(info["data_rows"], 2)
        self.assertEqual(info["expected_columns"], 2)

    def test_bom_variants_and_multibyte_newline(self):
        text = "h1\th2\r\n上\t\"下\r\n页\"\r\n甲\t乙"
        for marker, encoding in [
            (codecs.BOM_UTF8, "utf-8"),
            (codecs.BOM_UTF16_LE, "utf-16-le"),
            (codecs.BOM_UTF16_BE, "utf-16-be"),
            (codecs.BOM_UTF32_LE, "utf-32-le"),
            (codecs.BOM_UTF32_BE, "utf-32-be"),
        ]:
            with self.subTest(encoding=encoding):
                path = self.make_file("data-" + encoding + ".tsv", marker + text.encode(encoding))
                info = self.report(path)
                self.assertEqual(info["encoding"], encoding)
                self.assertEqual(info["delimiter"], "\t")
                self.assertEqual(info["records"], 3)
                self.assertEqual(info["encoding_basis"], "bom")
                dst = self.root / (encoding + ".csv")
                result = self.cli("normalize", path, dst, "--output-delimiter", "comma", "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.read_rows(dst), [["h1", "h2"], ["上", "下\r\n页"], ["甲", "乙"]])
                self.assertEqual(path.read_bytes(), marker + text.encode(encoding))

    def test_bomless_wide_encodings(self):
        for encoding in ["utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"]:
            with self.subTest(encoding=encoding):
                path = self.make_file(encoding + ".csv", "id,name\n001,Amy\n002,Bob\n".encode(encoding))
                info = self.report(path)
                self.assertEqual(info["encoding"], encoding)
                self.assertEqual(info["encoding_basis"], "nul-pattern-heuristic")

    def test_explicit_encoding(self):
        path = self.make_file("gb.csv", "姓名,年龄\n张三,21\n".encode("gb18030"))
        report = self.report(path, "--encoding", "gb18030")
        self.assertEqual(report["encoding_basis"], "explicit")
        self.assertEqual(report["expected_columns"], 2)
        target = self.root / "out.csv"
        result = self.cli("normalize", path, target, "--encoding", "gb18030")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_rows(target), [["姓名", "年龄"], ["张三", "21"]])

    def test_explicit_generic_utf16_honors_bom(self):
        path = self.make_file("data.csv", codecs.BOM_UTF16_BE + "a,b\n1,2".encode("utf-16-be"))
        report = self.report(path, "--encoding", "utf-16")
        self.assertEqual(report["encoding"], "utf-16-be")
        self.assertEqual(report["bom"], "UTF-16 BE")

    def test_semicolon_quoted_commas(self):
        path = self.make_file("data.csv", b'id;notes\n1;"a,b"\n2;"c,d"')
        report = self.report(path)
        self.assertEqual(report["delimiter"], ";")
        self.assertEqual(report["expected_columns"], 2)

    def test_pipe_delimiter(self):
        path = self.make_file("data.csv", b"id|name\n1|Amy")
        self.assertEqual(self.report(path)["delimiter"], "|")

    def test_header_issues_ragged_blank_and_examples(self):
        path = self.make_file("data.csv", b"\nid,,id\n1,2,3\n4,5\n\n6,7,8,9\n")
        info = self.report(path, "--delimiter", "comma", "--max-issues", 2, code=1)
        self.assertEqual(info["issues"], {"blank_header": 1, "blank_record": 2, "duplicate_header": 1, "uneven_row": 2})
        self.assertEqual(info["expected_columns"], 3)
        self.assertEqual(info["records"], 6)
        self.assertEqual(info["data_rows"], 3)
        self.assertEqual(len(info["examples"]), 2)
        self.assertEqual(info["examples_omitted"], 4)

    def test_no_header(self):
        path = self.make_file("data.csv", b"a,a\nb,b\n")
        self.assertEqual(self.report(path, "--no-header")["data_rows"], 2)
        self.assertEqual(self.report(path, code=1)["issues"], {"duplicate_header": 1})

    def test_empty_and_single_column(self):
        path = self.make_file("empty.csv", b"")
        self.assertEqual(self.report(path, code=1)["issues"], {"empty_table": 1})
        path = self.make_file("one.tsv", b"field\nfoo\nbar")
        self.assertEqual(self.report(path)["expected_columns"], 1)

    def test_nul_report(self):
        path = self.make_file("data.csv", b"h1,h2\nA,\x00B\n")
        self.assertEqual(self.report(path, code=1)["issues"], {"nul_character": 1})

    def test_physical_line_end_for_multiline_ragged(self):
        path = self.make_file("data.csv", b'id,name\n1,"first\nsecond",extra\n')
        info = self.report(path, "--delimiter", "comma", code=1)
        self.assertEqual(info["examples"], [
            {"kind": "uneven_row", "record": 2, "physical_line_end": 3,
             "expected": 2, "actual": 3},
        ])

    def test_normalization_preserves_cr_quoted_delimiters_and_blank(self):
        path = self.make_file("data.tsv", b'id\tnote\n1\t"line\rbreak,comma"\n\n2\t"quote ""inside"""\n3\n')
        dst = self.root / "clean.csv"
        result = self.cli("normalize", path, dst, "--delimiter", "tab", "--output-delimiter", ",")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_rows(dst), [
            ["id", "note"], ["1", "line\rbreak,comma"], [], ["2", 'quote "inside"'], ["3"]
        ])
        self.assertFalse(dst.read_bytes().startswith(codecs.BOM_UTF8))

    def test_exclusive_creation_and_no_overwrite(self):
        source = self.make_file("data.csv", b"id,name\n1,Amy")
        dst = self.make_file("exists.csv", b"untouched")
        code = self.cli("normalize", source, dst, "--json")
        self.assertEqual(code.returncode, 2)
        self.assertIn("already exists", json.loads(code.stderr)["error"])
        self.assertEqual(dst.read_bytes(), b"untouched")
        self.assertEqual(self.cli("normalize", source, source).returncode, 2)
        self.assertEqual(source.read_bytes(), b"id,name\n1,Amy")

    def test_bad_utf8_does_not_create_destination(self):
        source = self.make_file("bad.csv", b"id,name\n1,\xff")
        target = self.root / "new.csv"
        result = self.cli("normalize", source, target, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--encoding", result.stderr)
        self.assertFalse(target.exists())

    def test_malformed_quote_does_not_create_destination(self):
        source = self.make_file("bad.csv", b'id,name\n1,"never closed')
        target = self.root / "new.csv"
        result = self.cli("normalize", source, target, "--delimiter", "comma")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(target.exists())

    def test_long_field_crossing_sample_boundary(self):
        long_value = "abc," * 20_000
        source = self.make_file("long.csv", ('id,note\n1,"' + long_value + '"\n2,done').encode())
        info = self.report(source)
        self.assertEqual(info["delimiter"], ",")
        self.assertEqual(info["records"], 3)

    def test_explicit_field_limit(self):
        source = self.make_file("data.csv", b"a,b\n1,123456")
        result = self.cli("inspect", source, "--delimiter", ",", "--field-limit", "4", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("field larger", result.stderr)

    def test_invalid_delimiter(self):
        source = self.make_file("data.csv", b"a,b\n1,2")
        result = self.cli("inspect", source, "--delimiter", "two", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("one character", result.stderr)

    def test_invalid_output_delimiter(self):
        source = self.make_file("data.csv", b"a,b\n1,2")
        target = self.root / "out.csv"
        result = self.cli("normalize", source, target, "--output-delimiter", "", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(target.exists())

    def test_version(self):
        self.assertEqual(self.cli("--version").stdout.strip(), "0.1.0")


if __name__ == "__main__":
    unittest.main()
