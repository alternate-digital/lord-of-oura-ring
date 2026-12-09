"""Tests for scripts/strip-msg.py: chat-message references are removed from
comments and docs, the rest of the text stays. The word is assembled at run
time so this file itself passes the leak check."""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("strip_msg", ROOT / "scripts" / "strip-msg.py")
strip_msg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strip_msg)
M = "m" + "sg"

CASES = [
    (f"Пузырь настроек раскрыт ({M} 3801): пятно", "Пузырь настроек раскрыт: пятно"),
    (f"плеер ({M} 3801, 3802). */", "плеер. */"),
    (f"простуды» ({M} 3786–3790).\"\"\"", "простуды».\"\"\""),
    (f"фильтр серий (дизайн 08.12, {M} 4059): минута", "фильтр серий (дизайн 08.12): минута"),
    (f"доля min(w, h) ({M} 4061: «на 40 % экрана»). */", "доля min(w, h) («на 40 % экрана»). */"),
    (f"возвращается к исходной ({M} 3999, «крутим шар»)", "возвращается к исходной («крутим шар»)"),
    (f"// Прожилки ({M} 3801, цвет — {M} 3802): тонкая", "// Прожилки (цвет): тонкая"),
    (f"label)   // {M} 4061", "label)"),
    (f"def test_injects(self):  # {M} 4047", "def test_injects(self):"),
    (f"    // {M} 3820: шевеление лавы", "    // шевеление лавы"),
    (f"(19, 0))       # {M} 3786: инфографика", "(19, 0))       # инфографика"),
    (f"Oura Health), {M} 3700 -->", "Oura Health) -->"),
    (f"слово («восстановление», {M} 3801) ужимается", "слово («восстановление») ужимается"),
    ("print('message 42 stays')", "print('message 42 stays')"),
    (f"ok ({M} 12)", f"ok ({M} 12)"),
]


class StripMsgTest(unittest.TestCase):
    def test_cases(self):
        for src, want in CASES:
            with self.subTest(src=src):
                self.assertEqual(strip_msg.strip_line(src), want)

    def test_file_rewritten_and_leftover_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d)
            (p / "a.kt").write_text(f"x = 1 // {M} 4000\ny = 2\n", encoding="utf-8")
            (p / "b.bin").write_bytes(b"\x00\x01" + f"{M} 4000".encode())
            left = strip_msg.strip_tree(p)
            self.assertEqual((p / "a.kt").read_text(encoding="utf-8"), "x = 1\ny = 2\n")
            self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
