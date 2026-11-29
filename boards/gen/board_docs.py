"""Images of the tester board for docs/board.html (KiCad 10's python, on the host).

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/board_docs.py [--only 3d,sch]

Reads the generated project (run charz_bringup_board.py first) and writes docs/img/board/:

- 3D renders (kicad-cli, high quality) on the docs page colour, as JPEG: the whole top and bottom, an oblique view,
  and close-ups cropped from one large top / bottom render through a board-mm window, so the page's hotspot overlay
  (TOP_WINDOW) lines up with the board exactly.
- every schematic sheet as SVG (kicad-cli, no drawing sheet), coordinates rounded to 0.01 mm to halve the size.
- views.json: the windows and the measured scale, for the page and for checking.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

from common import GF803, KICAD_CLI, KI_3D

PROJ = 'mezz70-ice40-charz-bringup'
BOARD_DIR = os.path.join(GF803, 'boards', PROJ)
PCB = os.path.join(BOARD_DIR, PROJ + '.kicad_pcb')
SCH = os.path.join(BOARD_DIR, PROJ + '.kicad_sch')
OUT = os.path.join(GF803, 'docs', 'img', 'board')
W, H = 132.0, 70.0                  # board outline, mm (facts.json)
BG = (0x0c, 0x13, 0x11)             # docs page inset colour (--bg-inset)

# board-mm windows (x1, y1, x2, y2), y down as in pcbnew.  The Pmod pins stand 7.6 mm off the top edge and the
# USB-C shell ~1 mm off the right edge, so the top window has room for both.  docs/board.html places its hotspots
# in TOP_WINDOW's coordinates.
TOP_WINDOW = (-3.0, -10.0, 136.0, 73.0)
BOTTOM_WINDOW = (-3.0, -10.0, 135.0, 73.0)
CROPS_TOP = {
    'island': ((-1.0, -1.0, 46.0, 71.0), 'analog island'),
    'cob': ((34.0, 8.0, 78.0, 66.0), 'COB receptacle, 100 ohm column, DUT rails'),
    'digital': ((74.0, -10.0, 136.0, 71.0), 'iCE40, FT2232H, USB-C, power'),
}
CROPS_BOTTOM = {
    'modes': ((52.0, 14.0, 76.0, 58.0), 'contact-mode switches (back side)'),
}
BIG = (5600, 3150)                  # top / bottom render size; at zoom 1.5 the board spans ~34 px/mm
SHEET_ORDER = ['root', 'dut', 'fpga', 'usb', 'power', 'rails', 'io', 'apower', 'avdd', 'bias', 'smu', 'amode']


def env():
    e = dict(os.environ)
    for v in ('KICAD8_3DMODEL_DIR', 'KICAD9_3DMODEL_DIR', 'KICAD10_3DMODEL_DIR'):
        e.setdefault(v, KI_3D)
    return e


def render(path, *args, size=BIG, zoom=1.5):
    r = subprocess.run([KICAD_CLI, 'pcb', 'render', *args, '--zoom', str(zoom), '--quality', 'high',
                        '--background', 'transparent',
                        '--width', str(size[0]), '--height', str(size[1]), '-o', path, PCB],
                       capture_output=True, text=True, env=env())
    if r.returncode or not os.path.exists(path):
        raise SystemExit(f'kicad-cli render failed: {r.stdout[-400:]} {r.stderr[-400:]}')
    return Image.open(path).convert('RGBA')


def flat(img):
    """Composite on the page colour (the renders are transparent around the board)."""
    bg = Image.new('RGBA', img.size, BG + (255,))
    return Image.alpha_composite(bg, img).convert('RGB')


def board_scale(img, mirror=False):
    """Pixel position of the board outline from the alpha channel: the middle row spans x = 0..W, the middle column
    y = 0..H (nothing overhangs the outline there).  Returns (mm -> px) for x and y."""
    a = img.getchannel('A')
    w, h = img.size
    row = [a.getpixel((x, h // 2)) > 128 for x in range(w)]
    col = [a.getpixel((w // 2, y)) > 128 for y in range(h)]
    x0, x1 = row.index(True), w - 1 - row[::-1].index(True)
    y0, y1 = col.index(True), h - 1 - col[::-1].index(True)
    sx, sy = (x1 - x0) / W, (y1 - y0) / H
    assert abs(sx / sy - 1) < 0.01, (sx, sy)          # orthographic: one scale
    s = (sx + sy) / 2
    if mirror:                                        # bottom view: board x runs right to left
        return (lambda x: x1 - x * s), (lambda y: y0 + y * s), s
    return (lambda x: x0 + x * s), (lambda y: y0 + y * s), s


def crop(img, fx, fy, win, mirror=False):
    x1, y1, x2, y2 = win
    xa, xb = sorted((fx(x1), fx(x2)))
    box = tuple(round(v) for v in (xa, fy(y1), xb, fy(y2)))
    return img.crop(box)


def save_jpg(img, name, width=None):
    if width and img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
    path = os.path.join(OUT, name)
    img.save(path, 'JPEG', quality=88, optimize=True, progressive=True)
    print(f'  {name}: {img.width} x {img.height}, {os.path.getsize(path) // 1024} KB')
    return img.size


def alpha_trim(img, margin=0.03):
    """Crop a transparent render to what was drawn, with a margin; refuse a clipped one."""
    x0, y0, x1, y1 = img.getchannel('A').point(lambda v: 255 if v > 8 else 0).getbbox()
    w, h = img.size
    if x0 == 0 or y0 == 0 or x1 == w or y1 == h:
        raise SystemExit('oblique render is clipped by the frame: lower its --zoom')
    m = round(margin * max(x1 - x0, y1 - y0))
    return img.crop((max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)))


def views():
    tmp = tempfile.mkdtemp(prefix='board_docs_')
    info = {}
    try:
        print('top (high quality, %d x %d)' % BIG)
        top = render(os.path.join(tmp, 'top.png'), '--side', 'top')
        fx, fy, s = board_scale(top)
        info['top'] = dict(window=TOP_WINDOW, px_per_mm=round(s, 3))
        save_jpg(flat(crop(top, fx, fy, TOP_WINDOW)), 'top.jpg', 2400)
        for name, (win, what) in CROPS_TOP.items():
            info[name] = dict(window=win, what=what)
            save_jpg(flat(crop(top, fx, fy, win)), f'{name}.jpg', 1800)

        print('bottom')
        bot = render(os.path.join(tmp, 'bottom.png'), '--side', 'bottom')
        fx, fy, s = board_scale(bot, mirror=True)
        info['bottom'] = dict(window=BOTTOM_WINDOW, px_per_mm=round(s, 3), mirrored=True)
        save_jpg(flat(crop(bot, fx, fy, BOTTOM_WINDOW, True)), 'bottom.jpg', 2400)
        for name, (win, what) in CROPS_BOTTOM.items():
            info[name] = dict(window=win, what=what, mirrored=True)
            save_jpg(flat(crop(bot, fx, fy, win, True)), f'{name}.jpg', 1400)

        print('oblique')
        obl = render(os.path.join(tmp, 'oblique.png'), '--side', 'top', '--rotate', '-42,0,32', '--perspective',
                     size=(3600, 2400), zoom=0.85)
        save_jpg(flat(alpha_trim(obl)), 'oblique.jpg', 2400)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return info


NUM = re.compile(r'(-?\d+\.\d{3,})')
SVG_MARGIN = 4.0                    # mm of paper around the drawn content


def content_box(text):
    """Bounding box (mm) of what a kicad-cli schematic SVG draws: path points (M / L; arcs by endpoint +- radius),
    rects except the page background at the origin, circles.  The invisible search <text> is left out."""
    xs, ys = [], []
    for d in re.findall(r' d="([^"]*)"', text, re.S):
        toks = re.findall(r'[A-Za-z]|-?\d+(?:\.\d+)?', d)
        i, cmd = 0, ''
        while i < len(toks):
            if toks[i].isalpha():
                cmd, i = toks[i], i + 1
            elif cmd in ('M', 'L') and i + 1 < len(toks):
                xs.append(float(toks[i]))
                ys.append(float(toks[i + 1]))
                i += 2
            elif cmd == 'A' and i + 6 < len(toks):
                r, x, y = float(toks[i]), float(toks[i + 5]), float(toks[i + 6])
                xs += [x - r, x + r]
                ys += [y - r, y + r]
                i += 7
            else:
                i += 1
    for x, y, w, h in re.findall(r'<rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.-]+)" height="([\d.-]+)"', text):
        x, y, w, h = map(float, (x, y, w, h))
        if x == 0 and y == 0:
            continue
        xs += [x, x + w]
        ys += [y, y + h]
    for cx, cy, r in re.findall(r'<circle cx="([\d.-]+)" cy="([\d.-]+)" r="([\d.-]+)"', text):
        cx, cy, r = map(float, (cx, cy, r))
        xs += [cx - r, cx + r]
        ys += [cy - r, cy + r]
    return min(xs), min(ys), max(xs), max(ys)


def crop_svg(text):
    """Shrink the page to the drawing plus SVG_MARGIN (thumbnails and the lightbox then show the circuit, not an
    empty sheet); the page-colour background rect follows."""
    x1, y1, x2, y2 = content_box(text)
    x1, y1, x2, y2 = x1 - SVG_MARGIN, y1 - SVG_MARGIN, x2 + SVG_MARGIN, y2 + SVG_MARGIN
    w, h = x2 - x1, y2 - y1
    text, n = re.subn(r'width="[\d.]+mm" height="[\d.]+mm" viewBox="[^"]*"',
                      f'width="{w:.2f}mm" height="{h:.2f}mm" viewBox="{x1:.2f} {y1:.2f} {w:.2f} {h:.2f}"', text, 1)
    assert n == 1, 'no svg size to rewrite'
    text = re.sub(r'<rect x="0" y="0" width="[\d.]+" height="[\d.]+"',
                  f'<rect x="{x1:.2f}" y="{y1:.2f}" width="{w:.2f}" height="{h:.2f}"', text, 1)
    return text


def schematic():
    tmp = tempfile.mkdtemp(prefix='board_sch_')
    sheets = []
    try:
        r = subprocess.run([KICAD_CLI, 'sch', 'export', 'svg', '--exclude-drawing-sheet', '-o', tmp, SCH],
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit('kicad-cli sch export svg failed: ' + r.stderr[-400:])
        for f in sorted(os.listdir(tmp)):
            stem = f[:-4]
            sheet = 'root' if stem == PROJ else stem[len(PROJ) + 1:]
            text = open(os.path.join(tmp, f), encoding='utf-8').read()
            text = NUM.sub(lambda m: ('%.2f' % float(m.group(1))).rstrip('0').rstrip('.'), text)
            text = crop_svg(re.sub(r'\n\s+', '\n', text))
            out = os.path.join(OUT, f'sch_{sheet}.svg')
            open(out, 'w', encoding='utf-8', newline='\n').write(text)
            sheets.append(sheet)
            print(f'  sch_{sheet}.svg: {os.path.getsize(out) // 1024} KB')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    missing = set(SHEET_ORDER) - set(sheets)
    assert not missing, f'sheets not exported: {missing}'
    return [s for s in SHEET_ORDER if s in sheets]


def main(argv):
    only = set(argv[argv.index('--only') + 1].split(',')) if '--only' in argv else {'3d', 'sch'}
    if not os.path.exists(PCB):
        raise SystemExit(f'{PCB} missing: run boards/gen/charz_bringup_board.py first')
    os.makedirs(OUT, exist_ok=True)
    meta_path = os.path.join(OUT, 'views.json')
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    if '3d' in only:
        meta['views'] = views()
    if 'sch' in only:
        print('schematic')
        meta['sheets'] = schematic()
    meta['source'] = f'boards/{PROJ} (boards/gen/board_docs.py)'
    json.dump(meta, open(meta_path, 'w', encoding='utf-8'), indent=1)


if __name__ == '__main__':
    main(sys.argv[1:])
