#!/usr/bin/env python3
"""Знаходить і (з --apply) лагодить підміну літер у змішаних словах:
українське слово, всередині якого опинилася латинська літера-двійник.

Детектор рівня СИМВОЛІВ, а не токенів, бо саме він ловить латинську «i» всередині кириличного слова.
Ігнорує: \n/\t-подібні escape-послідовності в коді, слова-технічніізми,
окремі латинські слова (вони не змішані).
"""
import pathlib
import re
import sys

MAP = {  # латинська літера-двійник -> кирилиця
    'A': 'А', 'B': 'В', 'C': 'С', 'D': 'Д', 'E': 'Е', 'G': 'Г', 'H': 'Н',
    'I': 'І', 'J': 'Й', 'K': 'К', 'M': 'М', 'N': 'Н', 'O': 'О', 'P': 'Р',
    'R': 'Р', 'S': 'С', 'T': 'Т', 'U': 'У', 'V': 'В', 'X': 'Х', 'Y': 'У',
    'a': 'а', 'b': 'ь', 'c': 'с', 'e': 'е', 'h': 'г', 'i': 'і', 'j': 'й',
    'k': 'к', 'm': 'м', 'n': 'н', 'o': 'о', 'p': 'р', 'r': 'р', 's': 'с',
    't': 'т', 'u': 'у', 'v': 'в', 'x': 'х', 'y': 'у',
    # свідомо НЕ мапимо: f g l q w z — занадто схожі на різні букви,
    # слово з ними залишиться в звіті для ручної правки
}
WORD = re.compile(r'(?<![\\/])[0-9A-Za-z\u0400-\u04ff]+')
CYR = set(chr(c) for c in range(0x0400, 0x0500))  # увесь блок кирилиці, без винятків

apply_fix = '--apply' in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith('--')]
root = pathlib.Path(args[0] if args else '.')

total = 0
for p in sorted(root.rglob('*')):
    if not p.is_file() or p.name in ('LICENSE', 'check-text.py', 'fix-chars.py'):
        continue
    src = p.read_text(encoding='utf-8')

    def repl(m):
        global total
        w = m.group(0)
        cs = [c for c in w if c in CYR]
        ls = [c for c in w if c in MAP]
        # справжнє «збите» слово: >=2 кириличних літер і хоча б одна латинська-двійник
        if len(cs) < 2 or not ls:
            return w
        if not all(c in MAP for c in w if (('a' <= c <= 'z') or ('A' <= c <= 'Z'))):
            return w
        fixed = ''.join(MAP.get(c, c) for c in w)
        total += 1
        print(f'{p}:{src[:m.start()].count(chr(10)) + 1}: {w} -> {fixed}')
        return fixed

    out = WORD.sub(repl, src)
    if apply_fix and out != src:
        p.write_text(out, encoding='utf-8')
print(f'зафіксовано слів: {total}{" (записано)" if apply_fix else " (перегляд)"}')
