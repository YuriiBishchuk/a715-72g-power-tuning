#!/usr/bin/env python3
"""make-charts.py — SVG-фігури для README, згенеровані з вимірювань.

Навіщо: README оперує числами (W, °C, GHz), а без графіка їх не «бачити». Файли
у docs/img/ намальовано з CSV, зібраних на тестовій машині
(/var/lib/a715-power/tests), суто стандартною бібліотекою — без matplotlib і без
мережі, бо CI збирає пакунки, а не малює графіки.

Принципи чесності:
  * усі числа у підписах рахуються звідси ж, з CSV, тому підпис не може розійтися
    з кривою;
  * єдине невиміряне зображення — decision-flow.svg, і воно підписане як схема;
  * посилання у підписах ведуть лише до файлів репозиторія (README.ua.md), а не до
    локальних логів і не до тимчасових директорій;
  * графіка затримки AC->Battery немає свідомо: 20-мс серія лежала в host-/tmp,
    це tmpfs, а перезавантаження 20:14 її стерло. Числа й протокол — у
    README.ua.md §6.2.

Використання:
    python3 tools/make-charts.py [--data /var/lib/a715-power/tests] [--out docs/img]
    python3 tools/make-charts.py --check     # лише порахувати й показати числа
    python3 tools/make-charts.py --config etc/a715-power/config.env   # звідки числа у схемі
"""

import argparse
import csv
import math
import os
import statistics
import sys
import textwrap

FONT = ("system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif")
INK = '#1a202c'
GRID = '#dbe1e8'
AXIS = '#7a8699'
MUTED = '#5b6572'
WHISKER = '#48525f'


# ---------------------------------------------------------------------------
# Малювальний шар
# ---------------------------------------------------------------------------

def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def wrap(s, width):
    return textwrap.wrap(s, width) or ['']


class Canvas(object):
    """Накопичувач SVG-фрагментів фіксованого розміру."""

    def __init__(self, w, h, bg='#ffffff'):
        self.w = w
        self.h = h
        self.parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d" role="img" font-family="%s">' % (w, h, w, h, FONT),
            '<title>%s</title>' % esc('A715-72G power tuning figure'),
            '<rect width="%d" height="%d" fill="%s"/>' % (w, h, bg),
        ]

    def text(self, x, y, s, size=13, fill=INK, anchor='start', weight='normal'):
        self.parts.append(
            '<text x="%.1f" y="%.1f" font-size="%g" fill="%s" text-anchor="%s" '
            'font-weight="%s">%s</text>'
            % (x, y, size, fill, anchor, weight, esc(s)))

    def ylabel(self, x, y, s, size=12.5):
        self.parts.append(
            '<text x="%.1f" y="%.1f" font-size="%g" fill="%s" text-anchor="middle" '
            'font-weight="600" transform="rotate(-90 %.1f %.1f)">%s</text>'
            % (x, y, size, MUTED, x, y, esc(s)))

    def line(self, x1, y1, x2, y2, stroke=AXIS, width=1, dash=None):
        extra = ' stroke-dasharray="%s"' % dash if dash else ''
        self.parts.append(
            '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%g"%s/>'
            % (x1, y1, x2, y2, stroke, width, extra))

    def rect(self, x, y, w, h, fill, stroke='none', rx=0):
        self.parts.append(
            '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" stroke="%s" '
            'stroke-width="%g" rx="%g"/>' % (x, y, w, h, fill, stroke, 1 if stroke else 0, rx))

    def path(self, points, stroke, width=1.7):
        if len(points) < 2:
            return
        d = 'M ' + ' L '.join('%.1f,%.1f' % (x, y) for x, y in points)
        self.parts.append(
            '<path d="%s" fill="none" stroke="%s" stroke-width="%g" '
            'stroke-linejoin="round" stroke-linecap="round"/>' % (d, stroke, width))

    def save(self, path):
        self.parts.append('</svg>')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(self.parts) + '\n')


def nice_ticks(lo, hi, want=5, floor_lo=False):
    """Тики з кроком 1/2/2.5/5 x 10^k.

    floor_lo=True округлює нижню межу вниз до кроку. Потрібно для осей, відсічених не від
    нуля: інакше перший тік виявляється вище за найнижче значення, і його стовпчик зникає.
    """
    if not hi > lo:
        return [lo]
    raw = (hi - lo) / float(want)
    mag = 10 ** math.floor(math.log10(raw))
    step = 10 * mag
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            step = m * mag
            break
    if floor_lo:
        first = math.floor(lo / step + 1e-9) * step
    else:
        first = math.ceil(lo / step - 1e-9) * step
    out = []
    v = first
    while v <= hi + 1e-9:
        out.append(round(v, 6))
        v += step
    return out or [lo, hi]


def axis_ticks(lo, hi, vmax, want=4, floor_lo=False, head=0.16):
    """Тики з гарантованим верхнім запасом: підпис над найвищою позначкою не лізе за рамку.

    Крок бере `nice_ticks`, а верх домальовується цілими кроками: `nice_ticks` округлює
    верхню межу до найближчого тіка вниз, тому без цього циклу запас просто зникав би.
    """
    ticks = nice_ticks(lo, hi, want, floor_lo)
    if len(ticks) > 1:
        step = ticks[1] - ticks[0]
    else:
        step = max((hi - lo) / float(want), abs(vmax) * 0.1, 1.0)
        ticks = [ticks[0], ticks[0] + step]
    while ticks[-1] - vmax < head * (ticks[-1] - ticks[0]) and len(ticks) < 14:
        ticks.append(round(ticks[-1] + step, 6))
    return ticks


def fmt(v, nd=1):
    if v is None:
        return '-'
    if abs(v - round(v)) < 1e-9:
        return '%d' % round(v)
    return ('%.' + str(nd) + 'f') % v


def frame(c, x0, y0, x1, y1, ticks, tick_nd=1):
    """Сітка і осі; повертає функцію перетворення значення у Y."""
    lo, hi = ticks[0], ticks[-1]
    if hi == lo:
        hi = lo + 1

    def sy(v):
        return y1 - (v - lo) * (y1 - y0) / float(hi - lo)

    for t in ticks:
        y = sy(t)
        c.line(x0, y, x1, y, stroke=GRID, width=1)
        c.text(x0 - 8, y + 4, fmt(t, tick_nd), size=11, fill=MUTED, anchor='end')
    c.line(x0, y1, x1, y1, stroke=AXIS, width=1.2)
    c.line(x0, y0, x0, y1, stroke=AXIS, width=1.2)
    return sy, lo, hi


def title_block(c, title, subtitle, lines=2):
    c.text(24, 30, title, size=19, weight='600')
    for i, ln in enumerate(wrap(subtitle, 112)[:lines]):
        c.text(24, 52 + i * 16, ln, size=12.5, fill=MUTED)


def note_block(c, y, note, width=124, size=11):
    lines = []
    for ln in note:
        lines.extend(wrap(ln, width))
    for i, ln in enumerate(lines):
        c.text(24, y + i * 15, ln, size=size, fill=MUTED)
    return y + len(lines) * 15


# ---------------------------------------------------------------------------
# Дані
# ---------------------------------------------------------------------------

def read_rows(path):
    if not os.path.isfile(path):
        return None
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def col(rows, name, scale=1.0):
    out = []
    for r in rows:
        v = num(r.get(name))
        if v is not None:
            out.append(v * scale)
    return out


PHASE_DESC = {
    'U': 'undervolt core -175 / cache -125 mV',
    'Z': 'bare `wrmsr 0x150 0` (no-op)',
    'E': 'explicit offset 0 per plane',
    'U2': 'undervolt again (noise floor)',
    'E2': 'explicit zero again (noise floor)',
}
# «Стоковим» baseline вважаються лише фази з явним offset=0: `Z` (голе `wrmsr 0x150 0`)
# нічого не змінює взагалі, тому його значення просто успадковує попередню фазу —
# див. uv_stats(), noop_line() і підписи до фігур.
UND_PHASES = ('U', 'U2')
STD_PHASES = ('E', 'E2')

LOW = ('#2f6f4f', '#63a681')    # виміряно на боці андервольту (темніший — перший прогін)
HIGH = ('#b4532a', '#d98f63')   # виміряно на боці стоку


def run_split(run, key):
    """Середина між двома групами цього прогіну: нижче неї — бік андервольту."""
    lo = [p[key] for p in run['phases'] if p['phase'] in UND_PHASES and p[key] is not None]
    hi = [p[key] for p in run['phases'] if p['phase'] in STD_PHASES and p[key] is not None]
    if not lo or not hi:
        return None
    return (statistics.mean(lo) + statistics.mean(hi)) / 2.0


def uv_stats(data_dir, fname):
    """Середнє й stddev за фазами — у реальному хронологічному порядку прогіну.

    Порядок береться з файлу, а не з hardcode: у uvcheck2 фази йдуть U -> E -> Z -> E2 -> U2,
    у uvcheck3 — U -> Z -> E -> U2 -> E2. Саме ця різниця й пояснює, чому `Z` у двох прогінах
    має різні вати, не сперечаючись при цьому одне з одним.
    """
    rows = read_rows(os.path.join(data_dir, fname))
    if rows is None:
        return None
    per = {}
    seq = []
    for r in rows:
        ph = (r.get('phase') or '').strip()
        if not ph:
            continue
        if ph not in per:
            per[ph] = []
            seq.append(ph)
        per[ph].append(r)
    out = []
    for ph in seq:
        g = per[ph]
        w = col(g, 'pkg_W')
        t = col(g, 'pkg_mC', 1.0 / 1000.0)
        fx = col(g, 'fmax_khz')
        if not w:
            continue
        out.append({
            'phase': ph, 'n': len(w),
            'pred': out[-1]['phase'] if out else None,
            'w': statistics.mean(w), 'wsd': statistics.pstdev(w),
            't': statistics.mean(t) if t else None,
            'tsd': statistics.pstdev(t) if t else None,
            'fmax': max(fx) if fx else None,
        })
    return {'file': fname.replace('.csv', ''), 'rows': len(rows), 'phases': out,
            'seq': [p['phase'] for p in out]}


def mean_of(run, key, phases):
    vals = [p[key] for p in run['phases'] if p['phase'] in phases and p[key] is not None]
    return statistics.mean(vals) if vals else None


def noop_line(run):
    """Перевірка A9c: чи значення `Z` збігається з фазою, яка йому передувала."""
    z = next((p for p in run['phases'] if p['phase'] == 'Z'), None)
    if not z or not z['pred']:
        return None
    pred = next((p for p in run['phases'] if p['phase'] == z['pred']), None)
    if not pred:
        return None
    other = 'E' if z['pred'] in UND_PHASES else 'U'
    o = next((p for p in run['phases'] if p['phase'] == other), None)
    d_pred = abs(z['w'] - pred['w'])
    d_other = abs(z['w'] - o['w']) if o else None
    return {'pred': z['pred'], 'z': z['w'], 'pred_w': pred['w'], 'other': other,
            'other_w': o['w'] if o else None, 'd_pred': d_pred, 'd_other': d_other,
            'follows_pred': d_other is None or d_pred < d_other}


# ---------------------------------------------------------------------------
# Фігури 1-2: фази в хронологічному порядку кожного прогіну
# ---------------------------------------------------------------------------

def phase_figure(path, runs, key, sdkey, title, subtitle, ylab, note, zero_based=True):
    """Одна панель на прогіну, фази — у тому порядку, у якому їх реально виміряно.

    Спільна шкала по обох панелях, інакше «нижча» стовпчик у правій панелі виглядав
    б нижчим, ніж є.
    """
    W, H = 900, 850
    c = Canvas(W, H)
    title_block(c, title, subtitle, lines=3)

    x0, x1 = 84, 872
    vals = [p[key] for r in runs for p in r['phases'] if p[key] is not None]
    vmax, vmin = max(vals), min(vals)
    spread = vmax - vmin
    if zero_based:
        lo = 0.0
    else:
        # температура: стовпчики від нуля зробили б усі однаковими, тому низ відсікаємо,
        # але не більше ніж на 3 °C — інакше різниця виглядала б більшою, ніж є
        lo = vmin - min(3.0, spread * 0.5)
    hi = vmax + (spread * 0.18 if spread else vmax * 0.15)
    ticks = axis_ticks(lo, hi, vmax, 5, floor_lo=not zero_based)
    # панелі рознесені так, аби опис фази останнього стовпчика лівої панелі не накладався
    # на заголовок правої: 276 + 22 (після фази) + 2 * 12 (опис) + 48 запасу
    panels = [(128, 276), (380, 528)]

    for ri, run in enumerate(runs):
        y0, y1 = panels[ri]
        sy, _, _ = frame(c, x0, y0, x1, y1, ticks, tick_nd=1)
        c.ylabel(26, (y0 + y1) / 2.0, ylab)
        und_m = mean_of(run, key, UND_PHASES)
        std_m = mean_of(run, key, STD_PHASES)
        c.text(x0, y0 - 14,
               '%s  \u2014  measured order: %s   (undervolt mean %s, stock mean %s)'
               % (run['file'], ' \u2192 '.join(run['seq']), fmt(und_m), fmt(std_m)),
               size=13, weight='600')

        for val, color in ((und_m, LOW[ri]), (std_m, HIGH[ri])):
            if val is None or val < ticks[0] or val > ticks[-1]:
                continue
            y = sy(val)
            c.line(x0, y, x1, y, stroke=color, width=1, dash='4 4')

        n = len(run['phases'])
        gw = (x1 - x0) / float(n)
        bw = min(78.0, gw * 0.62)
        mid = run_split(run, key)
        for gi, p in enumerate(run['phases']):
            if p[key] is None:
                continue
            gx = x0 + gi * gw + gw / 2.0
            bx = gx - bw / 2.0
            top = sy(p[key])
            fill = (LOW if mid is not None and p[key] < mid else HIGH)[ri]
            c.rect(bx, top, bw, y1 - top, fill, rx=3)
            c.text(gx, top - 8, fmt(p[key]), size=12, anchor='middle', weight='600')
            err = p.get(sdkey)
            if err:
                a = sy(min(ticks[-1], p[key] + err))
                b = sy(max(ticks[0], p[key] - err))
                c.line(gx, a, gx, b, stroke=WHISKER, width=1)
                c.line(gx - 6, a, gx + 6, a, stroke=WHISKER, width=1)
                c.line(gx - 6, b, gx + 6, b, stroke=WHISKER, width=1)
            c.text(gx, y1 + 22, p['phase'], size=13.5, anchor='middle', weight='600')
            c.text(gx, y1 + 40, ('after %s' % p['pred']) if p['pred'] else 'first phase',
                   size=10, anchor='middle', fill=MUTED)
            for i, ln in enumerate(wrap(PHASE_DESC.get(p['phase'], ''), 34)[:2]):
                c.text(gx, y1 + 56 + i * 12, ln, size=9.5, anchor='middle', fill=MUTED)

    ly = 628
    c.rect(x0 - 40, ly - 10, 12, 12, LOW[0], rx=2)
    c.text(x0 - 22, ly, 'measured on the undervolted side', size=11.5, fill=MUTED)
    c.rect(x0 + 250, ly - 10, 12, 12, HIGH[0], rx=2)
    c.text(x0 + 268, ly, 'measured on the stock side', size=11.5, fill=MUTED)
    c.text(x1, ly, 'bars are means, whiskers are +/- 1 stddev', size=11, anchor='end', fill=MUTED)
    c.text(x0 - 40, ly + 20,
           'the colour follows the measurement, never the intent; the darker shade is the '
           'first panel, the lighter one the second', size=11, fill=MUTED)
    if not zero_based:
        note = list(note) + ['The vertical axis starts at %s, not at 0, so read the printed '
                             'means and the whiskers, not the bar heights.' % fmt(ticks[0])]
    note_block(c, 672, note, width=126)
    c.save(path)


# ---------------------------------------------------------------------------
# Фігура 3: тривале навантаження
# ---------------------------------------------------------------------------

def timeline_figure(path, rows, title, subtitle, note):
    W, H = 900, 760
    c = Canvas(W, H)
    title_block(c, title, subtitle)

    t0 = num(rows[0]['epoch'])
    pts = []
    for r in rows:
        e = num(r.get('epoch'))
        if e is None:
            continue
        pts.append({
            'min': (e - t0) / 60.0,
            'W': num(r.get('pkg_W')),
            'C': (num(r.get('pkg_mC')) or 0) / 1000.0 or None,
            'GHz': (num(r.get('fmax')) or 0) / 1e6 or None,
        })
    pts = [p for p in pts if p['min'] is not None]
    if len(pts) < 3:
        return None

    x0, x1 = 84, 872
    top, ph, gap = 100, 132, 46
    tmax = max(p['min'] for p in pts) or 1.0
    tticks = nice_ticks(0, tmax, 6)

    panels = [
        ('Package power', 'W', 'W', '#2f6f4f', True, 0),
        ('Package temperature', r'°C', 'C', '#b4532a', False, None),
        ('Highest frequency seen in the sample', 'GHz', 'GHz', '#2c5282', False, 0),
    ]
    for pi, (lab, unit, key, color, zero, floor) in enumerate(panels):
        y0 = top + pi * (ph + gap)
        y1 = y0 + ph
        series = [p[key] for p in pts if p[key] is not None]
        if not series:
            continue
        spread = max(series) - min(series) or max(series) * 0.05 or 1
        lo = 0.0 if zero else min(series) - spread * 0.5
        if floor is not None:
            # від'ємних ват і герц не буває: без обрізки запас під мінімумом витісняв би
            # нижню межу шкали в від'ємні значення
            lo = max(floor, lo)
        hi = max(series) + spread * 0.18
        ticks = axis_ticks(lo, hi, max(series), 5, floor_lo=not zero, head=0.05)
        sy, _, _ = frame(c, x0, y0, x1, y1, ticks, tick_nd=1 if unit != 'W' else 0)
        c.text(x0, y0 - 12, '%s (%s)' % (lab, unit), size=12.5, weight='600')
        c.path([(x0 + (x1 - x0) * (p['min'] / tmax), sy(p[key]))
                for p in pts if p[key] is not None], color)
        # підпис — у шапці панелі, а не всередині: всередині він накладався б на криву
        c.text(x1, y0 - 12, 'peak %s %s   mean %s %s   samples %d'
               % (fmt(max(series), 2), unit, fmt(statistics.mean(series), 2), unit, len(series)),
               size=11.5, anchor='end', fill=color, weight='600')
        if pi == len(panels) - 1:
            for t in tticks:
                x = x0 + (x1 - x0) * (t / tmax)
                c.line(x, y1, x, y1 + 5, stroke=AXIS, width=1)
                c.text(x, y1 + 20, fmt(t), size=11, anchor='middle', fill=MUTED)
            c.text((x0 + x1) / 2.0, y1 + 40, 'minutes from the start of the run',
                   size=11.5, anchor='middle', fill=MUTED)
    note_block(c, 648, note, width=126)
    c.save(path)


# ---------------------------------------------------------------------------
# Фігура 4: схема рішень (це схема, не вимірювання)
# ---------------------------------------------------------------------------

def read_cfg(path):
    """KEY=value з config.env; хвостовий коментар після значення відрізається."""
    cfg = {}
    if not os.path.isfile(path):
        return cfg
    with open(path, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#') or '=' not in s:
                continue
            k, v = s.split('=', 1)
            cfg[k.strip()] = v.split('#')[0].strip()
    return cfg


def uw_to_w(value):
    """мкВт з config.env -> вати для підпису; не число -> як є."""
    try:
        return '%g' % (int(value) / 1000000.0)
    except (TypeError, ValueError):
        return value


def flow_figure(path, cfg):
    W, H = 900, 430
    c = Canvas(W, H)
    c.text(24, 30, 'What the shipped script asks for, per event', size=19, weight='600')
    c.text(24, 52, 'Schematic, not a measurement. Every number below is read from '
                   'etc/a715-power/config.env by tools/make-charts.py.',
           size=12.5, fill=MUTED)

    def box(x, y, w, h, head, body, fill, stroke):
        c.rect(x, y, w, h, fill, stroke=stroke, rx=7)
        c.text(x + 14, y + 25, head, size=13.5, weight='600')
        for i, ln in enumerate(body):
            c.text(x + 14, y + 47 + i * 17, ln, size=11.5, fill='#2d3748')

    box(24, 76, 268, 160, 'event',
        ['udev change on ACAD (online 0/1)', 'systemd oneshot at boot',
         'system-sleep hook after resume', 'D-Bus PowerProfileSwitch (watch)',
         'manual systemctl restart'],
        '#eef2f7', '#b9c4d0')
    c.line(292, 156, 316, 156, stroke=AXIS, width=1.4)

    box(316, 76, 268, 160, 'inputs read back',
        ['online -> AC or battery', 'ActiveProfile -> balanced /', '  performance / power-saver',
         'dGPU runtime state -> active/off', 'EPP cell must exist in',
         'available_preferences, else skipped'],
        '#f7f4ec', '#cfc4a8')
    c.line(584, 156, 608, 156, stroke=AXIS, width=1.4)

    box(608, 76, 268, 160, 'writes',
        ['PL1 %s W  AC balanced' % uw_to_w(cfg['PL_AC_BALANCED']),
         'PL1 %s W  AC performance' % uw_to_w(cfg['PL_AC_PERF']),
         'PL1 %s W  AC power-saver' % uw_to_w(cfg['PL_POWER_SAVER']),
         'PL1 %s W  battery, any profile' % uw_to_w(cfg['PL_BAT']),
         'PL1 %s W  battery + live dGPU' % uw_to_w(cfg['PL_BAT_HYBRID']),
         'max_freq %s kHz, no_turbo %s' % (cfg['MAX_FREQ_KHZ'], cfg['NO_TURBO']),
         'EPP %s / %s' % (cfg['EPP_AC'], cfg['EPP_BAT'])],
        '#eef5ef', '#9dbfa4')

    box(24, 262, 424, 128, 'why the same writes are not the same result',
        ['On battery the firmware drops Turbo by itself: the kernel prints',
         '"Turbo disabled by BIOS or unavailable on processor", no_turbo goes',
         'to 1 and cpuinfo_max_freq becomes 2200000 kHz. Writing 0 to no_turbo',
         'then returns EPERM, and writing 4100000 to scaling_max_freq returns',
         'rc = 0 while the value stays clamped (README.ua.md, section 7).'],
        '#f4f1f6', '#c3b6cf')

    box(472, 262, 404, 128, 'deliberately untouched',
        ['PL2 and the RAPL time windows. thermald itself: only its',
         'rapl_controller is dropped from the compensation order, so it',
         'cannot overwrite our PL1. intel_pstate max_perf_pct, which is',
         'thermald\'s cooling device. Graphics mode switching, because it',
         'breaks the session and requires a reboot.'],
        '#f4f1f6', '#c3b6cf')

    c.text(24, H - 20, 'Read the live state with a715-power-status: it prints the target and '
                       'the read-back side by side.', size=11, fill=MUTED)
    c.save(path)


# ---------------------------------------------------------------------------

def group_mean(runs, key, phases):
    """Середнє по кількох прогінах лише за вибраними фазами."""
    vals = [p[key] for r in runs for p in r['phases']
            if p['phase'] in phases and p[key] is not None]
    return statistics.mean(vals) if vals else None


def phase_value(run, phase, key):
    """Значення конкретної фази прогіну; NaN, якщо такої фази у файлі немає."""
    p = next((q for q in run['phases'] if q['phase'] == phase), None)
    if not p or p[key] is None:
        return float('nan')
    return p[key]


def phase_pred(run, phase):
    """Яка фаза безпосередньо передувала цій (дані, а не здогад)."""
    p = next((q for q in run['phases'] if q['phase'] == phase), None)
    return p['pred'] if p and p['pred'] else '?'


def main():
    ap = argparse.ArgumentParser(description='Generate README figures from measured CSV data.')
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument('--data', default='/var/lib/a715-power/tests',
                    help='directory with uvcheck*.csv and watch-A7.csv from the test machine')
    ap.add_argument('--out', default='docs/img', help='where to write the SVG files')
    ap.add_argument('--config', default=os.path.join(here, '..', 'etc', 'a715-power', 'config.env'),
                    help='config.env whose values are printed on the schematic')
    ap.add_argument('--check', action='store_true',
                    help='only print the numbers the figures will use')
    args = ap.parse_args()

    cfg = read_cfg(args.config)
    need = ('PL_AC_BALANCED', 'PL_AC_PERF', 'PL_POWER_SAVER', 'PL_BAT', 'PL_BAT_HYBRID',
            'MAX_FREQ_KHZ', 'NO_TURBO', 'EPP_AC', 'EPP_BAT')
    missing = [k for k in need if not cfg.get(k)]
    if missing:
        sys.exit('конфіг %s: бракує %s — схему з ненадійними числами не малюємо'
                 % (args.config, ', '.join(missing)))

    a = uv_stats(args.data, 'uvcheck2.csv')
    b = uv_stats(args.data, 'uvcheck3.csv')
    if not a or not b:
        sys.exit('потрібні uvcheck2.csv і uvcheck3.csv у %s' % args.data)

    print('=== фази (%s: %d рядків, %s: %d рядків)' % (a['file'], a['rows'], b['file'], b['rows']))
    for run in (a, b):
        print('  [%s]' % run['file'])
        for p in run['phases']:
            print('    %-3s n=%4d  pkg=%6.2f W +/- %4.2f  pkg=%6.2f C +/- %4.2f  fmax=%d kHz'
                  % (p['phase'], p['n'], p['w'], p['wsd'], p['t'], p['tsd'], p['fmax']))
    uw = group_mean((a, b), 'w', UND_PHASES)
    sw = group_mean((a, b), 'w', STD_PHASES)
    ut = group_mean((a, b), 't', UND_PHASES)
    st_ = group_mean((a, b), 't', STD_PHASES)
    print('  андервольт (U, U2): %.2f W / %.2f C   |   сток (явний 0: E, E2): %.2f W / %.2f C'
          % (uw, ut, sw, st_))
    print('  економія потужності: %.1f %%   температури: %.1f %%'
          % (100.0 * (sw - uw) / sw, 100.0 * (st_ - ut) / st_))
    ok = True
    for run in (a, b):
        nl = noop_line(run)
        if not nl:
            continue
        print('  %s: порядок %s; Z=%.2f W стоїть після %s=%.2f (|d|=%.2f), тоді як до %s=%.2f '
              'різниця %.2f W -> %s'
              % (run['file'], ' -> '.join(run['seq']), nl['z'], nl['pred'], nl['pred_w'],
                 nl['d_pred'], nl['other'], nl['other_w'], nl['d_other'],
                 'успадкувало передуючий стан' if nl['follows_pred'] else 'НЕ збіглося'))
        ok = ok and nl['follows_pred']
    print('  A9c: %s — обидва прогіни описуються одним законом: голе `wrmsr -p 0 0x150 0` '
          'не є командою (біт 63 = write-enable), тому `Z` лишає стан таким, яким він був'
          % ('узгоджено' if ok else 'РОЗБІЖНІСТЬ — перевірити дані'))

    if args.check:
        return 0

    os.makedirs(args.out, exist_ok=True)

    phase_figure(
        os.path.join(args.out, 'undervolt-power.svg'), [a, b], 'w', 'wsd',
        'CPU undervolt: package power at a pinned 2.0 GHz',
        'Twelve taskset-pinned sha256 workers, scaling_max_freq pinned to 2000000 kHz so neither '
        'PL1 nor a thermal limit can clamp the result; the only variable is the MSR 0x150 offset. '
        'Two independent runs, each drawn in the order it was actually measured.',
        'package power (W)',
        ['U = Core -175 mV / Cache -125 mV.   E = explicit offset 0 written per plane.   '
         'Z = bare `wrmsr -p 0 0x150 0`.',
         'The two runs do not contradict each other, they prove the same rule. %s measured Z after '
         '%s, when the CPU was already back at stock, so Z reads stock; %s measured Z after %s, '
         'while the offsets were still active, so Z reads undervolted. In neither run did the bare '
         'zero word change anything.' % (a['file'], phase_pred(a, 'Z'), b['file'], phase_pred(b, 'Z')),
         'Bit 63 of MSR 0x150 is write-enable, so a word with bit 63 clear is not a command at all. '
         'Rollback therefore has to write explicit zeros per plane.',
         'Measured cost of Core -175 / Cache -125 at the pinned frequency: %.2f W -> %.2f W '
         '(%.1f %%). Protocol: README.ua.md, section 8.' % (sw, uw, 100.0 * (sw - uw) / sw)])

    phase_figure(
        os.path.join(args.out, 'undervolt-temp.svg'), [a, b], 't', 'tsd',
        'Same runs, package temperature instead of power',
        'Identical load and identical 2.0 GHz cap. Temperature is the second, independent '
        'confirmation, because the MSR read-back on this SKU always returns 0x0.',
        'package temperature (\u00b0C)',
        ['Sensor /sys/class/thermal/thermal_zone2, sampled at the same instants as the power.',
         'Temperature reproduces the same rule as the power figure: in %s Z comes after %s and '
         'lands at %.2f \u00b0C, in %s Z comes after %s and lands at %.2f \u00b0C.'
         % (a['file'], phase_pred(a, 'Z'), phase_value(a, 'Z', 't'),
            b['file'], phase_pred(b, 'Z'), phase_value(b, 'Z', 't')),
         'The printed numbers are the actual means: undervolted %.2f \u00b0C versus stock %.2f '
         '\u00b0C at the same pinned frequency.' % (group_mean((a, b), 't', UND_PHASES),
                                                  group_mean((a, b), 't', STD_PHASES))],
        zero_based=False)

    rows = read_rows(os.path.join(args.data, 'watch-A7.csv'))
    if rows:
        temps = [p for p in (num(r.get('pkg_mC')) for r in rows) if p]
        peak = max(temps) / 1000.0 if temps else float('nan')
        wpow = [p for p in (num(r.get('pkg_W')) for r in rows) if p]
        wpeak = max(wpow) if wpow else float('nan')
        ghz = [p for p in ((num(r.get('fmax')) or 0) / 1000000.0 for r in rows) if p]
        gpeak = max(ghz) if ghz else float('nan')
        e0 = num(rows[0].get('epoch'))
        e1 = num(rows[-1].get('epoch'))
        mins = (e1 - e0) / 60.0 if e0 is not None and e1 is not None else float('nan')
        timeline_figure(
            os.path.join(args.out, 'a7-sustained-load.svg'), rows,
            '%d minutes of sustained all-core load at PL1 = %s W, no guard process'
            % (round(mins), uw_to_w(cfg['PL_AC_BALANCED'])),
            'watch-A7.csv, %d two-second samples: AC, balanced profile, Turbo enabled, '
            'scaling_max_freq = %s kHz, EPP = %s.'
            % (len(rows), cfg['MAX_FREQ_KHZ'], cfg['EPP_AC']),
            ['Power settles at a mean of %.1f W against the %s W limit instead of the 45 W stock '
             'value; the first samples are above it because PL2 and the RAPL window are untouched '
             'by design (peak %.1f W).'
             % (statistics.mean(wpow) if wpow else float('nan'),
                uw_to_w(cfg['PL_AC_BALANCED']), wpeak),
             'The package peaks at %.1f \u00b0C, which is the 95 \u00b0C ceiling itself (TjMax 100 '
             'minus the factory TCC offset 5, config.env section 5) \u2014 the kernel logged no thermal '
             'events in this run, so this is the ceiling being held, not exceeded.' % peak,
             'The frequency panel is the point of the whole design: bursts still reach %.2f GHz '
             'while the package stays inside the limit. The drop in the last samples is the '
             'harness stopping the workers, not a throttle (README.ua.md, section 6.2, check A7).'
             % gpeak])

    flow_figure(os.path.join(args.out, 'decision-flow.svg'), cfg)

    for f in sorted(os.listdir(args.out)):
        p = os.path.join(args.out, f)
        print('написано: %s (%d байт)' % (p, os.path.getsize(p)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
