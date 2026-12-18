#!/usr/bin/env python3
"""Детектор підмінених літер: ASCII-літера всередині кириличного слова
(і навпаки — кирилиця всередині латинського слова). Це рівно той клас
помилок, який псує український текст у коментарях."""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')
CYR = ''.join(chr(c) for c in range(0x0400, 0x0500))
WORD = re.compile(r'(?<![\\/])[0-9A-Za-z\u0400-\u04ff]+')
LAT = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')
CYS = set(CYR) - set('ў')

hits = 0
for p in sorted(ROOT.rglob('*')):
    if not p.is_file() or p.suffix in ('.png', '.jpg', '.out'):
        continue
    try:
        text = p.read_text(encoding='utf-8')
    except Exception:
        continue
    for ln, line in enumerate(text.splitlines(), 1):
        for w in WORD.findall(line):
            kinds = {('c' if c in CYS else 'l') for c in w if c in LAT or c in CYS}
            if len(kinds) == 2:
                # виключаємо легітимні гібриди типу "udev-правило" — вони
                # розбиваються дефісом, тому сюди не потрапляють
                hits += 1
                print(f'{p}:{ln}: {w}')
print(f'разом підозрілих слів: {hits}')
sys.exit(0)
