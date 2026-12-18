#!/usr/bin/env python3
"""Гейт тексту для української документації проєкту.

Ловить два класи помилок, які я роблю системно:

  1) підмінені літери — ASCII-літера всередині кириличного слова або
     кирилиця всередині латинського слова;
  2) влучання CJK (ієрогліфи, кани, fullwidth-форми) у текст, де їх
     бути не має.

Вихід != 0, якщо щось знайдено АБО якщо самоперевірка детекторів не
пройшла. Самоперевірка тут не розкіш: «мертвий» регулярний вираз дає
зелений гейт і нічого не гарантує. Саме так мало статися з варіантом
`LC_ALL=C grep -P '[\\x{4e00}-...]'`, який на коді >= U+100 видає
помилку (і в if-конструкції мовчки означає «не знайдено»), і з тим
самим grep без -P у C-локалі. Тому реалізація одна, на Python, і не
залежить від локалі.

Сам файл свідомо НЕ містить жодного CJK-літерального символу: проби
складаються з escape-послідовностей. Інакше детектор знаходив би сам
себе в інструменті, який його запускає.

Використання:
    python3 tools/check-text.py [каталог | окремий файл]     (типово .)
"""
import pathlib
import re
import sys

# --- детектор 2: CJK -------------------------------------------------------
CJK = re.compile(
    '['
    '\u3000-\u303f'   # CJK symbols and punctuation
    '\u3040-\u30ff'   # hiragana + katakana
    '\u3130-\u318f'   # hangul compatibility jamo
    '\u3400-\u4dbf'   # CJK unified ideographs extension A
    '\uf900-\ufaff'   # CJK compatibility ideographs
    '\u4e00-\u9fff'   # CJK unified ideographs
    '\uff00-\uffef'   # halfwidth and fullwidth forms
    ']'
)

# --- детектор 1: гібрид латиниця/кирилиця в одному слові -------------------
CYR = ''.join(chr(c) for c in range(0x0400, 0x0500))
WORD = re.compile(r'(?<![\\/])[0-9A-Za-z\u0400-\u04ff]+')
LAT = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')
CYS = set(CYR) - set('\u045e')   # ў не входить в український алфавіт


def hybrid_count(text):
    n = 0
    for w in WORD.findall(text):
        kinds = {('c' if ch in CYS else 'l') for ch in w if ch in LAT or ch in CYS}
        if len(kinds) == 2:
            n += 1
    return n


def selftest():
    """Повертає список непорідок: (проба, що очікували, що отримали)."""
    # (текст, очікувано CJK, очікувано гібридів, пояснення)
    probes = [
        ('\u043f\u0456\u0434' + '\u540d' + '\u53eb', 1, 0, 'CJK у кириличному оточенні'),
        ('test \uff0c tail', 1, 0, 'fullwidth-кома (U+FF0C)'),
        ('\u3002', 1, 0, 'CJK-крапка самотужки'),
        ('governor\u043e\u043c', 0, 1, 'латинське коріння + кириличний суфікс'),
        ('udev-\u043f\u0440\u0430\u0432\u0438\u043b\u043e', 0, 0, 'легітимний дефісний гібрид'),
        ('\u0437\u0432\u0438\u0447\u0430\u0439\u043d\u0435 \u0441\u043b\u043e\u0432\u043e',
         0, 0, 'чистий кириличний текст'),
        ('scaling_governor = powersave', 0, 0, 'чистий ASCII-код'),
    ]
    bad = []
    for text, want_cjk, want_hyb, why in probes:
        got_cjk = len(CJK.findall(text))
        got_hyb = hybrid_count(text)
        if got_cjk < want_cjk or got_hyb != want_hyb:
            bad.append('%s: CJK %d!=%d, гібридів %d!=%d'
                       % (why, got_cjk, want_cjk, got_hyb, want_hyb))
    return bad


SKIP_DIRS = {'.git', '__pycache__'}
SKIP_SUFFIX = {'.png', '.jpg', '.jpeg', '.gif', '.pdf', '.gz', '.xz', '.zip'}

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')

problems = selftest()
if problems:
    print('САМОПЕРЕВІРКА ДЕТЕКТОРІВ НЕ ПРОЙШЛА:')
    for x in problems:
        print('  ' + x)
else:
    print('самоперевірка: ОК (7 проб, обидва детектори живі)')

cjk_hits = 0
hyb_hits = 0
files = 0
# Окремий ФАЙЛ як аргумент — не пастка: `rglob('*')` не повертає сам корінь, тому
# `check-text.py README.md` без цього рядка мовчки перевіряв 0 файлів і давав rc=0,
# тобто хибний PASS. Те саме стосується symlink-аргументу.
if ROOT.is_file() or ROOT.is_symlink():
    candidates = [ROOT]
else:
    candidates = sorted(ROOT.rglob('*'))
for p in candidates:
    if any(d in p.parts for d in SKIP_DIRS):
        continue
    if not p.is_file() or p.suffix in SKIP_SUFFIX:
        continue
    try:
        text = p.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        continue
    files += 1
    for ln, line in enumerate(text.splitlines(), 1):
        for m in CJK.finditer(line):
            cjk_hits += 1
            print('%s:%d: CJK U+%04X  %r' % (p, ln, ord(m.group()), line.strip()[:72]))
        for w in WORD.findall(line):
            kinds = {('c' if ch in CYS else 'l') for ch in w if ch in LAT or ch in CYS}
            if len(kinds) == 2:
                # легітимні гібриди типу "udev-правило" сюди не потрапляють:
                # їх розбиває дефіс, а WORD його не включає
                hyb_hits += 1
                print('%s:%d: гібрид %s' % (p, ln, w))

print('файлів перевірено: %d' % files)
print('CJK-влучань: %d' % cjk_hits)
print('гібридів латиниця/кирилиця: %d' % hyb_hits)

# Ненульовий вихід робить гейт примусовим: CI (build-deb.yml) падає на
# будь-якій знахідці, а не лише друкує її.
sys.exit(1 if (cjk_hits or hyb_hits or problems) else 0)
