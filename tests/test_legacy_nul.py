"""NUL compatibility tests, including an emulated pre-3.11 CSV reader."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = r"""
import csv
import runpy
original_reader = csv.reader
def reject_nuls(lines, *args, **kwargs):
    def checked_lines():
        for line in lines:
            if '\x00' in line:
                raise csv.Error('line contains NUL')
            yield line
    return original_reader(checked_lines(), *args, **kwargs)
csv.reader = reject_nuls
runpy.run_module('tabular_doctor', run_name='__main__')
"""


class LegacyNulTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args, legacy=False):
        command = [sys.executable, "-c", LEGACY] if legacy else [sys.executable, "-m", "tabular_doctor"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        return subprocess.run([*command, *map(str, args)], env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=15)

    def read_nul_rows(self, path, delimiter):
        # The legacy stdlib writer may quote NUL-containing fields even when
        # newer versions do not. Validate logical values, not optional quotes.
        # This fixed marker is independent of the production reader and is
        # absent from these fixtures; replacing it restores the expected NULs.
        text = path.read_bytes().decode("utf-8")
        marker = "\ufffd"
        self.assertNotIn(marker, text)
        rows = csv.reader(io.StringIO(text.replace("\x00", marker), newline=""),
                          delimiter=delimiter, strict=True)
        return [[cell.replace(marker, "\x00") for cell in row] for row in rows]

    def test_nul_roundtrip_with_quotes_multiline_and_private_use_characters(self):
        text = 'id;note\r\n1;"a\x00b;\ue000\r\nquote ""inside"""\r\n2;\ue001\x00\r\n'
        path = self.root / "nul.csv"
        path.write_bytes(text.encode("utf-8"))
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                info = self.cli("inspect", path, "--json", legacy=legacy)
                self.assertEqual(info.returncode, 1, info.stderr)
                report = json.loads(info.stdout)
                self.assertEqual(report["delimiter"], ";")
                self.assertEqual(report["issues"], {"nul_character": 2})
                self.assertEqual(report["examples"][0]["physical_line_end"], 3)
                out = self.root / ("legacy.csv" if legacy else "native.csv")
                result = self.cli("normalize", path, out, legacy=legacy)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.read_nul_rows(out, ";"), [
                    ["id", "note"], ["1", 'a\x00b;\ue000\r\nquote "inside"'],
                    ["2", "\ue001\x00"],
                ])
                self.assertEqual(path.read_bytes(), text.encode("utf-8"))

    def test_legacy_nul_field_limit_and_strict_quotes(self):
        path = self.root / "limit.csv"
        path.write_bytes(b"a,b\n1,12\x003\n")
        for legacy in (False, True):
            result = self.cli("inspect", path, "--delimiter", ",", "--field-limit", "4", legacy=legacy)
            self.assertEqual(result.returncode, 1, result.stderr)
            result = self.cli("inspect", path, "--delimiter", ",", "--field-limit", "3", legacy=legacy)
            self.assertEqual(result.returncode, 2)
            self.assertIn("field larger", result.stderr)
            malformed = self.root / "broken.csv"
            malformed.write_bytes(b'a,b\n1,"\x00oops')
            result = self.cli("inspect", malformed, "--delimiter", ",", legacy=legacy)
            self.assertEqual(result.returncode, 2)
            self.assertIn("unexpected end of data", result.stderr.lower())

    def test_legacy_preexisting_sentinel_and_delimiter(self):
        # unicode_escape can manufacture surrogate code points that cannot
        # occur in valid UTF-8. Marker selection must still preserve them.
        path = self.root / "escaped.csv"
        path.write_bytes(b"head,\\ud800\n1,\\x00\n")
        result = self.cli("inspect", path, "--encoding", "unicode_escape", "--delimiter", ",",
                          "--json", legacy=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        info = json.loads(result.stdout)
        self.assertEqual(info["issues"], {"nul_character": 1})
        path = self.root / "private.csv"
        path.write_bytes("a\ue000b\r\n1\ue000x\x00\ue001\r\n".encode("utf-8"))
        out = self.root / "private-out.csv"
        result = self.cli("normalize", path, out, "--delimiter", "\ue000", legacy=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_nul_rows(out, "\ue000"), [["a", "b"], ["1", "x\x00\ue001"]])
        self.assertEqual(path.read_bytes(), "a\ue000b\r\n1\ue000x\x00\ue001\r\n".encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
