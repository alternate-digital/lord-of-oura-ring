"""Every server module compiles without SyntaxWarning (invalid escapes in
embedded JS become SyntaxError in future Python versions)."""
import pathlib
import unittest
import warnings

ROOT = pathlib.Path(__file__).resolve().parents[1]


class SourceCompilesCleanTest(unittest.TestCase):
    def test_no_syntax_warnings(self):
        bad = []
        for path in sorted(ROOT.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                try:
                    compile(path.read_text(encoding="utf-8"), str(path), "exec")
                except SyntaxError as exc:
                    bad.append(f"{path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
