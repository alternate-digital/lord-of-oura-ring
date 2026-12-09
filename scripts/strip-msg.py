#!/usr/bin/env python3
"""Remove chat-message references ("msg" + number) from a source tree.

    scripts/strip-msg.py DIR    rewrite text files under DIR in place;
                                print what is left, exit 1 if anything is

The references are notes for the private history; the public tree keeps the
comment text around them. Rules run until the line stops changing; a
reference the rules do not cover is reported, not guessed at.
"""
import pathlib
import re
import sys

W = "m" + "sg"
REF = rf"{W} \d{{3,5}}(?:\s*[–-]\s*\d{{3,5}})?(?:,\s*\d{{3,5}})*"
RULES = [
    # "(REF)" alone
    (re.compile(rf"\s*\(\s*{REF}\s*\)", re.I), ""),
    # "(REF: text" / "(REF, text"
    (re.compile(rf"\(\s*{REF}\s*[:,]\s*", re.I), "("),
    # ", REF" / " — REF" after other text
    (re.compile(rf"\s*[,—–]\s*{REF}", re.I), ""),
    # comment that holds only REF
    (re.compile(rf"\s*(?://|#)\s*{REF}\s*$", re.I), ""),
    # comment that starts with REF
    (re.compile(rf"((?://|#|\*|<!--)\s*){REF}\s*[:,—–-]?\s*", re.I), r"\1"),
]
LEFT = re.compile(REF, re.I)


def strip_line(s: str) -> str:
    while True:
        t = s
        for rx, rep in RULES:
            t = rx.sub(rep, t)
        if t == s:
            return s
        s = t


def _text(p: pathlib.Path):
    data = p.read_bytes()
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def strip_tree(path) -> list:
    root = pathlib.Path(path)
    left = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() or ".git" in p.relative_to(root).parts:
            continue
        text = _text(p)
        if text is None:
            continue
        out = []
        for line in text.splitlines(keepends=True):
            body = line.rstrip("\r\n")
            end = line[len(body):]
            new = strip_line(body)
            if new != body and not new.strip():
                continue  # the line was only a reference
            out.append(new + end)
        new_text = "".join(out)
        if new_text != text:
            p.write_text(new_text, encoding="utf-8")
        for n, line in enumerate(new_text.splitlines(), 1):
            if LEFT.search(line):
                left.append(f"{p.relative_to(root)}:{n}")
    return left


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: strip-msg.py DIR")
    rest = strip_tree(sys.argv[1])
    for r in rest:
        print(r)
    sys.exit(1 if rest else 0)
