"""Placement / routing plot of a board -> PNG: courtyards with designators (front red, back blue), pads, tracks by
layer, optional DRC unconnected pairs.  KiCad 10 python:  plot.py BOARD.kicad_pcb OUT.png [--side F|B|both]
[--layers F.Cu,SIG2,...] [--drc DRC.json] [--zoom x0,y0,x1,y1] [--scale px_per_mm]"""
import json
import sys

import pcbnew
import wx

args = sys.argv[1:]
board, out = args[0], args[1]
opt = {args[i][2:]: args[i + 1] for i in range(2, len(args) - 1, 2)}
b = pcbnew.LoadBoard(board)
bb = b.GetBoardEdgesBoundingBox()
X0, Y0, X1, Y1 = bb.GetX() / 1e6, bb.GetY() / 1e6, bb.GetRight() / 1e6, bb.GetBottom() / 1e6
if 'zoom' in opt:
    X0, Y0, X1, Y1 = map(float, opt['zoom'].split(','))
S = float(opt.get('scale', 12 if 'zoom' not in opt else 40))
side = opt.get('side', 'both')
W, H = int((X1 - X0) * S) + 40, int((Y1 - Y0) * S) + 40
app = wx.App(False)
bmp = wx.Bitmap(W, H)
dc = wx.MemoryDC(bmp)
dc.SetBackground(wx.Brush(wx.Colour(18, 18, 18)))
dc.Clear()
gc = wx.GraphicsContext.Create(dc)


def P(x, y):
    return (x / 1e6 - X0) * S + 20, (y / 1e6 - Y0) * S + 20


LCOL = {'F.Cu': (220, 60, 60, 150), 'B.Cu': (70, 130, 240, 150), 'SIG2': (240, 200, 40, 150),
        'SIG3': (60, 210, 120, 150), 'PWR': (200, 90, 220, 150), 'GND': (150, 150, 150, 150)}
show = opt.get('layers', ','.join(LCOL)).split(',')
for t in b.GetTracks():
    ln = b.GetLayerName(t.GetLayer())
    if t.GetClass() == 'PCB_VIA':
        x, y = P(t.GetPosition().x, t.GetPosition().y)
        r = t.GetWidth(pcbnew.F_Cu) / 1e6 * S / 2
        gc.SetPen(wx.Pen(wx.Colour(230, 230, 230), 1))
        gc.SetBrush(wx.Brush(wx.Colour(90, 90, 90)))
        gc.DrawEllipse(x - r, y - r, 2 * r, 2 * r)
    elif ln in show:
        gc.SetPen(wx.Pen(wx.Colour(*LCOL.get(ln, (200, 200, 200, 150))), max(1, int(t.GetWidth() / 1e6 * S))))
        a, c = P(t.GetStart().x, t.GetStart().y), P(t.GetEnd().x, t.GetEnd().y)
        gc.StrokeLine(a[0], a[1], c[0], c[1])
font = wx.Font(max(6, int(S * 0.55)), wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
for fp in b.GetFootprints():
    back = fp.IsFlipped()
    if (side == 'F' and back) or (side == 'B' and not back):
        continue
    col = wx.Colour(90, 140, 255) if back else wx.Colour(255, 110, 90)
    for p in fp.Pads():
        bx = p.GetBoundingBox()
        x, y = P(bx.GetX(), bx.GetY())
        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.SetBrush(wx.Brush(wx.Colour(col.Red() // 2, col.Green() // 2, col.Blue() // 2)))
        gc.DrawRectangle(x, y, bx.GetWidth() / 1e6 * S, bx.GetHeight() / 1e6 * S)
    cy = fp.GetCourtyard(pcbnew.B_CrtYd if back else pcbnew.F_CrtYd).BBox() if hasattr(fp, 'GetCourtyard') else None
    r = fp.GetBoundingBox(False, False)
    if cy is not None and cy.GetWidth() > 0:
        x, y = P(cy.GetX(), cy.GetY()); w, h = cy.GetWidth() / 1e6 * S, cy.GetHeight() / 1e6 * S
    else:
        x, y = P(r.GetX(), r.GetY()); w, h = r.GetWidth() / 1e6 * S, r.GetHeight() / 1e6 * S
    gc.SetPen(wx.Pen(col, 1))
    gc.SetBrush(wx.TRANSPARENT_BRUSH)
    gc.DrawRectangle(x, y, w, h)
    gc.SetFont(font, col)
    tw, th = gc.GetTextExtent(fp.GetReference())[:2]
    gc.DrawText(fp.GetReference(), x + w / 2 - tw / 2, y + h / 2 - th / 2)
if 'drc' in opt:
    d = json.load(open(opt['drc'], encoding='utf-8'))
    gc.SetPen(wx.Pen(wx.Colour(255, 0, 255), 1))
    for u in d.get('unconnected_items', []):
        p = [(i['pos']['x'] * 1e6, i['pos']['y'] * 1e6) for i in u['items']]
        if len(p) == 2:
            a, c = P(*p[0]), P(*p[1])
            gc.StrokeLine(a[0], a[1], c[0], c[1])
gc.SetFont(wx.Font(10, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL), wx.Colour(200, 200, 200))
for x in range(int(X0 // 5 * 5), int(X1) + 1, 5):
    gc.DrawText(str(x), (x - X0) * S + 20, 2)
for y in range(int(Y0 // 5 * 5), int(Y1) + 1, 5):
    gc.DrawText(str(y), 0, (y - Y0) * S + 20)
dc.SelectObject(wx.NullBitmap)
bmp.SaveFile(out, wx.BITMAP_TYPE_PNG)
print('wrote', out, W, 'x', H)
