#!/usr/bin/env python3
"""Wordless picture: Santa's reindeer caught napping on Christmas Eve.

A tiny stdlib rasterizer draws the scene at 2x and box-downsamples to
1024x1024, then writes a PNG to /output/entry.png (or $MAKEFUN_OUTPUT_DIR).

The gag, with no written words anywhere: a big reindeer is fast asleep in
the snow using a wrapped gift as a pillow, one red harness strap buckled
on and the other trailing loose across the snow toward the waiting sleigh,
while Santa stands beside the sleigh with arms crossed, pocket watch out,
one boot tapping.
"""
import math
import os
import struct
import zlib

W = 1024
SS = 2
S = W * SS
px = bytearray(S * S * 3)


# Optional actor transform: scale/offset applied to the cast only, so the
# sky, moon and pines stay put while the gag fills more of the frame.
TX = None  # (scale, cx_in, cx_out, cy_in, cy_out)


def _t(x, y):
    if TX is None:
        return x, y
    s, cxi, cxo, cyi, cyo = TX
    return cxo + (x - cxi) * s, cyo + (y - cyi) * s


def _ts(v):
    return v * (TX[0] if TX else 1.0)


def span(y, x1, x2, c, alpha=1.0):
    if y < 0 or y >= S:
        return
    x1 = max(0, int(x1))
    x2 = min(S - 1, int(x2))
    if x2 < x1:
        return
    i = (y * S + x1) * 3
    n = x2 - x1 + 1
    if alpha >= 1.0:
        px[i:i + n * 3] = bytes(c) * n
    else:
        for j in range(i, i + n * 3, 3):
            for k in range(3):
                px[j + k] = int(px[j + k] * (1 - alpha) + c[k] * alpha)


def ellipse(cx, cy, rx, ry, c, rot=0.0, alpha=1.0):
    cx, cy = _t(cx, cy)
    rx, ry = _ts(rx), _ts(ry)
    cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
    cr, sr = math.cos(rot), math.sin(rot)
    ext = int(math.hypot(rx, ry)) + 2
    a = (cr / rx) ** 2 + (sr / ry) ** 2
    bcoef = 2 * cr * sr * (1 / rx ** 2 - 1 / ry ** 2)
    ccoef = (sr / rx) ** 2 + (cr / ry) ** 2
    for y in range(int(cy - ext), int(cy + ext + 1)):
        dy = y - cy
        b = bcoef * dy
        cc = ccoef * dy * dy - 1
        disc = b * b - 4 * a * cc
        if disc < 0:
            continue
        root = math.sqrt(disc)
        span(y, cx + (-b - root) / (2 * a), cx + (-b + root) / (2 * a),
             c, alpha)


def circle(cx, cy, r, c, alpha=1.0):
    ellipse(cx, cy, r, r, c, 0.0, alpha)


def poly(pts, c, alpha=1.0):
    pts = [(_t(x, y)[0] * SS, _t(x, y)[1] * SS) for x, y in pts]
    ys = [p[1] for p in pts]
    for y in range(int(min(ys)), int(max(ys) + 1)):
        nodes = []
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            if (y1 <= y < y2) or (y2 <= y < y1):
                nodes.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        nodes.sort()
        for i in range(0, len(nodes) - 1, 2):
            span(y, nodes[i], nodes[i + 1], c, alpha)


def line(x1, y1, x2, y2, w, c, alpha=1.0):
    """Thick round-capped segment as a capsule polygon plus end discs.
    Coordinates here are pre-transform; poly/circle apply the transform."""
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / d * w / 2, dx / d * w / 2
    poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
          (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], c, alpha)
    circle(x1, y1, w / 2, c, alpha)
    circle(x2, y2, w / 2, c, alpha)


def curve(pts, w, c, alpha=1.0):
    """Quadratic/cubic Bezier stroke through 3 or 4 control points."""
    if len(pts) == 3:
        pts = [pts[0],
               (pts[0][0] + 2 * (pts[1][0] - pts[0][0]) / 3,
                pts[0][1] + 2 * (pts[1][1] - pts[0][1]) / 3),
               (pts[2][0] + 2 * (pts[1][0] - pts[2][0]) / 3,
                pts[2][1] + 2 * (pts[1][1] - pts[2][1]) / 3),
               pts[2]]
    prev = pts[0]
    for i in range(1, 49):
        t = i / 48
        mt = 1 - t
        x = (mt ** 3 * pts[0][0] + 3 * mt * mt * t * pts[1][0]
             + 3 * mt * t * t * pts[2][0] + t ** 3 * pts[3][0])
        y = (mt ** 3 * pts[0][1] + 3 * mt * mt * t * pts[1][1]
             + 3 * mt * t * t * pts[2][1] + t ** 3 * pts[3][1])
        line(prev[0], prev[1], x, y, w, c, alpha)
        prev = (x, y)


def arc(cx, cy, r, a1, a2, w, c, alpha=1.0):
    prev = None
    n = max(8, int(abs(a2 - a1) * r))
    for i in range(n + 1):
        a = a1 + (a2 - a1) * i / n
        p = (cx + r * math.cos(a), cy + r * math.sin(a))
        if prev:
            line(prev[0], prev[1], p[0], p[1], w, c, alpha)
        prev = p


def rrect(x, y, w, h, r, c, alpha=1.0):
    poly([(x + r, y), (x + w - r, y), (x + w, y + r), (x + w, y + h - r),
          (x + w - r, y + h), (x + r, y + h), (x, y + h - r), (x, y + r)], c, alpha)
    for cx, cy in [(x + r, y + r), (x + w - r, y + r),
                   (x + r, y + h - r), (x + w - r, y + h - r)]:
        circle(cx, cy, r, c, alpha)


# Palette
NAVY1 = (18, 34, 74)
NAVY2 = (52, 84, 134)
MOON = (250, 238, 196)
SNOW = (238, 244, 252)
SNOW_SH = (196, 214, 238)
PINE = (24, 74, 54)
PINE_D = (16, 54, 40)
BROWN = (154, 98, 56)
BROWN_D = (122, 74, 40)
BROWN_L = (184, 130, 82)
CREAM = (238, 205, 164)
RED = (193, 39, 45)
RED_D = (150, 28, 36)
GOLD = (242, 179, 61)
GREEN = (46, 125, 82)
TEAL = (38, 128, 140)
SKIN = (242, 196, 155)
WHITE = (252, 252, 250)
INK = (38, 30, 34)
PINK = (232, 138, 140)


def sky_and_ground():
    for y in range(S):
        t = y / S
        if t < 0.66:
            k = t / 0.66
            c = tuple(int(NAVY1[i] + (NAVY2[i] - NAVY1[i]) * k) for i in range(3))
        else:
            c = SNOW
        row = bytes(c) * S
        px[y * S * 3:(y + 1) * S * 3] = row
    # stars (fixed pseudo-random scatter)
    seed = 7
    for _ in range(150):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = seed % 1000 + 10
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = seed % 430 + 16
        r = 1.6 + (seed % 3)
        circle(x, y, r, (255, 250, 220), 0.85)
    # moon with a sleepy crescent shadow and warm halo
    circle(140, 138, 96, (250, 238, 196), 0.16)
    circle(140, 138, 72, MOON)
    circle(112, 160, 11, (236, 220, 172))
    circle(164, 104, 8, (236, 220, 172))
    circle(150, 176, 7, (236, 220, 172))
    circle(98, 116, 6, (236, 220, 172))
    # distant hills
    ellipse(180, 700, 420, 130, (214, 228, 246))
    ellipse(860, 690, 430, 140, (220, 232, 248))
    ellipse(512, 1010, 760, 360, SNOW)
    # soft shadows under the actors
    ellipse(360, 826, 300, 42, SNOW_SH, alpha=0.65)
    ellipse(800, 818, 240, 36, SNOW_SH, alpha=0.6)
    ellipse(632, 822, 70, 16, SNOW_SH, alpha=0.6)


def pine(x, base, h, c=PINE):
    w = h * 0.42
    poly([(x - 8, base), (x + 8, base), (x + 6, base - h * 0.16),
          (x - 6, base - h * 0.16)], (96, 64, 42))
    for i, (yy, ww) in enumerate([(0.12, 1.0), (0.38, 0.76), (0.62, 0.5)]):
        top = base - h * (yy + 0.42)
        bot = base - h * yy
        poly([(x - w * ww / 2, bot), (x + w * ww / 2, bot), (x, top)],
             c if i % 2 == 0 else PINE_D)
    # snow dusting
    ellipse(x, base - h * 0.98, 14, 7, SNOW, alpha=0.9)


def gift(x, y, w, h, body, ribbon):
    rrect(x, y, w, h, 8, body)
    poly([(x, y + h), (x + w, y + h), (x + w - 10, y + h - 14),
          (x + 10, y + h - 14)], tuple(max(0, v - 26) for v in body))
    rrect(x + w / 2 - 11, y, 22, h, 4, ribbon)
    rrect(x, y + h / 2 - 10, w, 20, 4, ribbon)
    ellipse(x + w / 2 - w * 0.16, y - 6, w * 0.17, 10, ribbon, rot=-0.5)
    ellipse(x + w / 2 + w * 0.16, y - 6, w * 0.17, 10, ribbon, rot=0.5)
    circle(x + w / 2, y - 4, 10, ribbon)


def sleigh():
    # runners
    curve([(648, 796), (760, 824), (930, 820), (972, 772)], 10, GOLD)
    curve([(648, 796), (700, 768), (700, 740)], 9, GOLD)
    line(742, 788, 742, 742, 10, GOLD)
    line(896, 790, 896, 738, 10, GOLD)
    # body: sweeping red hull with a curled front (left)
    poly([(668, 640), (700, 742), (760, 776), (900, 776), (952, 724),
          (958, 636), (900, 612), (730, 612)], RED)
    ellipse(812, 700, 150, 82, RED)
    ellipse(812, 646, 148, 40, RED_D)
    ellipse(812, 640, 140, 34, (120, 22, 30))
    curve([(668, 640), (640, 600), (646, 556), (692, 548)], 20, RED)
    circle(694, 548, 17, GOLD)
    curve([(958, 636), (986, 600), (978, 560), (940, 552)], 18, RED)
    circle(938, 552, 15, GOLD)
    # gold trim + holly dots
    curve([(684, 700), (790, 748), (900, 742), (948, 692)], 8, GOLD)
    for x, y in [(740, 716), (812, 730), (884, 716)]:
        circle(x, y, 9, GREEN)
        circle(x + 12, y - 6, 6, RED_D)
    # gift pile spilling over the top
    gift(716, 556, 96, 78, TEAL, GOLD)
    gift(806, 540, 104, 88, GREEN, RED)
    gift(764, 486, 88, 72, (124, 74, 160), GOLD)
    gift(884, 576, 76, 62, GOLD, RED)
    # Santa's sack bulging behind the gifts
    ellipse(928, 592, 36, 46, (168, 44, 48), rot=0.25)
    curve([(908, 552), (928, 538), (948, 550)], 12, (140, 34, 38))
    # lantern hanging at the front, warm glow
    circle(942, 622, 50, (255, 206, 110), 0.20)
    line(938, 566, 942, 592, 6, INK)
    rrect(922, 592, 40, 54, 8, (64, 52, 44))
    rrect(930, 600, 24, 38, 6, (255, 214, 120))
    circle(942, 619, 9, (255, 240, 190))


def santa():
    # standing at x~632 facing left, arms crossed, boot tapping
    # legs and boots (one boot raised mid-tap)
    line(620, 716, 612, 792, 30, RED_D)
    line(652, 716, 664, 778, 30, RED_D)
    ellipse(600, 802, 30, 14, INK)                 # planted boot
    ellipse(676, 786, 30, 14, INK, rot=-0.35)      # tapping boot, toe up
    arc(690, 812, 26, -0.4, 1.2, 5, (140, 164, 198))
    arc(700, 818, 40, -0.3, 1.0, 5, (140, 164, 198))
    # coat
    ellipse(636, 640, 62, 96, RED)
    poly([(586, 580), (686, 580), (700, 724), (572, 724)], RED)
    ellipse(636, 720, 64, 15, WHITE)               # coat hem fur
    rrect(578, 664, 116, 30, 8, INK)               # belt
    rrect(622, 668, 30, 22, 4, GOLD)
    rrect(628, 673, 18, 12, 3, INK)
    line(636, 566, 636, 664, 14, WHITE)            # front fur trim
    # arms crossed tight: dark sleeves over the coat, white cuffs tucked in
    line(594, 592, 676, 644, 42, (110, 20, 28))
    line(682, 592, 596, 638, 42, (110, 20, 28))
    line(594, 592, 676, 644, 32, RED_D)
    line(682, 592, 596, 638, 32, (186, 36, 44))
    circle(674, 644, 14, WHITE)
    circle(598, 640, 14, WHITE)
    circle(662, 650, 11, SKIN)
    circle(610, 646, 11, SKIN)
    # pocket watch dangling from the crossed arms on a chain
    curve([(640, 652), (628, 686), (632, 706)], 4, GOLD)
    circle(634, 722, 19, GOLD)
    circle(634, 722, 14, WHITE)
    line(634, 722, 634, 711, 4, INK)
    line(634, 722, 643, 727, 4, INK)
    # head, beard, hat: beard low and wide, face clear above it
    ellipse(634, 556, 52, 56, WHITE)               # beard mass
    ellipse(594, 540, 24, 42, WHITE, rot=0.25)
    ellipse(672, 540, 24, 42, WHITE, rot=-0.25)
    circle(634, 508, 44, SKIN)
    ellipse(634, 548, 40, 30, WHITE)               # beard under the chin
    ellipse(612, 534, 26, 13, WHITE, rot=0.3)      # moustache
    ellipse(648, 534, 24, 12, WHITE, rot=-0.3)
    circle(628, 524, 11, (232, 120, 110))          # nose
    circle(598, 520, 12, PINK, alpha=0.7)          # cheeks
    circle(664, 520, 12, PINK, alpha=0.7)
    # exasperated face: brows up, eyes half-lidded, glancing left at the nap
    arc(610, 488, 14, math.pi * 1.1, math.pi * 1.8, 7, WHITE)
    arc(650, 488, 14, math.pi * 1.2, math.pi * 1.9, 7, WHITE)
    line(598, 504, 620, 504, 6, INK)
    line(640, 504, 662, 504, 6, INK)
    circle(604, 510, 5, INK)
    circle(646, 510, 5, INK)
    # hat flopping back
    poly([(592, 486), (676, 486), (660, 428), (606, 436)], RED)
    curve([(660, 428), (706, 420), (724, 462)], 30, RED)
    circle(726, 470, 19, WHITE)
    rrect(586, 474, 96, 26, 12, WHITE)


def reindeer():
    # tail up, dreaming
    ellipse(562, 646, 20, 32, CREAM, rot=-0.6)
    ellipse(566, 638, 13, 22, BROWN_L, rot=-0.6)
    # far legs tucked under
    curve([(500, 760), (540, 800), (596, 798)], 34, BROWN_D)
    ellipse(604, 796, 24, 15, INK, rot=0.15)
    # body: big curled loaf in the snow
    ellipse(386, 700, 208, 116, BROWN, rot=-0.06)
    ellipse(420, 742, 168, 76, BROWN_L, alpha=0.55)
    ellipse(300, 640, 120, 66, BROWN_L, alpha=0.5)
    # spots on the rump
    for x, y, r in [(500, 650, 13), (536, 692, 10), (472, 700, 9), (522, 628, 8)]:
        circle(x, y, r, CREAM, alpha=0.8)
    # near hind leg folded under the belly, hoof peeking out
    curve([(462, 756), (516, 788), (566, 786)], 40, BROWN)
    ellipse(578, 784, 24, 15, INK, rot=0.1)
    # front leg stretched out over the gift pillow
    curve([(268, 752), (220, 790), (150, 796)], 36, BROWN)
    ellipse(140, 796, 26, 16, INK, rot=0.1)
    # neck down to the pillow
    curve([(262, 660), (220, 690), (196, 716)], 86, BROWN)
    # head resting sideways on the gift
    ellipse(196, 706, 88, 62, BROWN, rot=0.35)
    ellipse(140, 736, 52, 38, CREAM, rot=0.35)     # muzzle
    ellipse(102, 752, 24, 18, RED, rot=0.35)       # glowing red nose
    circle(94, 744, 8, (255, 150, 140))
    # tongue lolling out, utterly out cold
    ellipse(128, 772, 15, 24, PINK, rot=0.25)
    # closed happy eye, cheek
    arc(196, 692, 20, math.pi * 0.12, math.pi * 0.88, 7, INK)
    circle(176, 722, 16, PINK, alpha=0.7)
    # ear flopped back
    ellipse(258, 648, 40, 18, BROWN_D, rot=-0.7)
    ellipse(258, 648, 26, 10, PINK, rot=-0.7)
    # antlers: one up, one squashed into the snow, bauble tangled on it
    for sx, sy, flip in [(232, 646, 1), (196, 632, -1)]:
        curve([(sx, sy), (sx + 6 * flip, sy - 62), (sx + 26 * flip, sy - 108)],
              13, (196, 158, 110))
        curve([(sx + 4 * flip, sy - 40), (sx + 38 * flip, sy - 66),
               (sx + 52 * flip, sy - 104)], 10, (196, 158, 110))
        curve([(sx + 14 * flip, sy - 78), (sx - 14 * flip, sy - 104),
               (sx - 20 * flip, sy - 140)], 9, (196, 158, 110))
    line(286, 566, 286, 592, 4, GOLD)
    circle(286, 606, 15, TEAL)
    circle(281, 600, 5, (190, 235, 240))
    # snore breath puffs drifting from the nose (no letters, just bubbles)
    for x, y, r, a in [(118, 682, 11, 0.5), (110, 644, 17, 0.42), (108, 600, 24, 0.34)]:
        circle(x, y, r, WHITE, alpha=a)
        arc(x, y, r - 3, math.pi * 0.9, math.pi * 1.7, 4, (190, 210, 235), alpha=0.8)


def harness():
    # collar with bells, buckled on around the neck/chest
    curve([(252, 622), (300, 690), (288, 772)], 30, RED)
    curve([(252, 622), (300, 690), (288, 772)], 30, RED)
    for x, y in [(272, 656), (290, 700), (290, 744)]:
        circle(x, y, 13, GOLD)
        circle(x - 4, y - 4, 4, (255, 232, 170))
        line(x - 7, y + 6, x + 7, y + 6, 4, (160, 110, 30))
    # one strap over the body, buckled shut
    curve([(330, 600), (392, 690), (386, 800)], 26, RED_D)
    rrect(372, 688, 34, 30, 6, GOLD)
    rrect(380, 695, 18, 16, 4, RED_D)
    # the other strap: never buckled. One end dangles open from the collar,
    # the rest trails in a wavy line across the snow toward the sleigh.
    curve([(292, 756), (340, 812), (402, 824)], 22, RED_D)
    rrect(396, 808, 34, 30, 6, GOLD)               # dangling open buckle
    rrect(404, 815, 18, 16, 4, SNOW)
    curve([(440, 812), (530, 848), (612, 832), (672, 780)], 24, RED_D)
    for x, y in [(512, 840), (592, 842)]:
        circle(x, y, 12, GOLD)
        circle(x - 4, y - 4, 4, (255, 232, 170))
        line(x - 6, y + 6, x + 6, y + 6, 4, (160, 110, 30))
    rrect(664, 750, 38, 32, 6, GOLD)               # open buckle, unlatched
    rrect(672, 757, 22, 18, 4, SNOW)
    line(702, 766, 728, 750, 7, GOLD)              # buckle tongue flipped out
    # snow kicked over the loose strap where it drags
    for x, y, r in [(512, 846, 20), (592, 850, 22)]:
        ellipse(x, y, r, r * 0.45, SNOW, alpha=0.85)


def alarm_clock():
    # snoozed alarm clock half-buried by the pillow, hands near midnight
    circle(330, 848, 34, RED)
    circle(330, 848, 27, WHITE)
    for k in range(12):
        a = k * math.pi / 6
        circle(330 + 21 * math.cos(a), 848 + 21 * math.sin(a), 2.6, INK)
    line(330, 848, 330, 830, 5, INK)
    line(330, 848, 344, 856, 5, INK)
    circle(330, 848, 4, RED)
    ellipse(306, 820, 15, 10, GOLD, rot=-0.6)      # bells, silent
    ellipse(354, 820, 15, 10, GOLD, rot=0.6)
    line(312, 878, 304, 892, 7, INK)
    line(348, 878, 356, 892, 7, INK)
    ellipse(330, 886, 52, 14, SNOW, alpha=0.85)    # drifted snow over its feet


def foreground():
    # falling snow
    seed = 99
    for _ in range(130):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = seed % 1010 + 6
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = seed % 990 + 8
        circle(x, y, 2.2 + (seed % 3), WHITE, alpha=0.75)
    # sparkle drifts
    for x, y in [(120, 900), (470, 930), (760, 910), (920, 940), (250, 960)]:
        ellipse(x, y, 70, 13, SNOW_SH, alpha=0.35)
    # Santa's boot prints pacing a short, impatient loop in the foreground
    for i, (x, y) in enumerate([(560, 884), (612, 902), (664, 884),
                                (716, 902), (664, 928), (612, 946),
                                (560, 928)]):
        ellipse(x, y, 17, 9, SNOW_SH, rot=0.5 if i % 2 else -0.5, alpha=0.8)
    # a shooting star over the sleigh
    line(760, 120, 872, 66, 5, (255, 250, 220), alpha=0.55)
    line(776, 132, 872, 80, 3, (255, 250, 220), alpha=0.35)
    circle(880, 62, 7, (255, 250, 220))


def main():
    global TX
    sky_and_ground()
    pine(46, 720, 330)
    pine(986, 730, 300)
    pine(918, 690, 190, PINE_D)
    pine(108, 690, 180, PINE_D)
    # string of warm lights sagging high between the far pines
    curve([(108, 420), (330, 492), (580, 478), (820, 420)], 4, (30, 40, 60))
    cols = [RED, GOLD, TEAL, (255, 150, 170), GREEN]
    for i in range(17):
        t = i / 16
        mt = 1 - t
        x = mt ** 3 * 108 + 3 * mt * mt * t * 330 + 3 * mt * t * t * 580 + t ** 3 * 820
        y = mt ** 3 * 420 + 3 * mt * mt * t * 492 + 3 * mt * t * t * 478 + t ** 3 * 420
        circle(x, y + 10, 13, cols[i % 5], alpha=0.25)
        circle(x, y + 10, 7, cols[i % 5])
    # cast scaled up and lifted so the gag fills the frame
    TX = (1.08, 512, 505, 700, 642)
    sleigh()
    santa()
    gift(64, 712, 210, 118, RED, GOLD)             # the pillow gift
    reindeer()
    harness()
    alarm_clock()
    TX = None
    foreground()
    # box downsample SSx -> 1024
    out = bytearray(W * W * 3)
    for y in range(W):
        for x in range(W):
            r = g = b = 0
            for dy in range(SS):
                base = ((y * SS + dy) * S + x * SS) * 3
                for dx in range(SS):
                    i = base + dx * 3
                    r += px[i]; g += px[i + 1]; b += px[i + 2]
            o = (y * W + x) * 3
            n = SS * SS
            out[o], out[o + 1], out[o + 2] = r // n, g // n, b // n
    raw = b"".join(b"\x00" + bytes(out[y * W * 3:(y + 1) * W * 3])
                   for y in range(W))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, W, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    dest_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(dest_dir, exist_ok=True)
    with open(os.path.join(dest_dir, "entry.png"), "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main()
