"""Small original vector drawings for the timing exercises. No installed fonts or image files."""
from __future__ import annotations

from functools import lru_cache
from math import cos, hypot, pi, sin, sqrt
import random

W, H, SCALE = 768, 432, 2
TITLE_H = 88
PAPER, INK = 0xFFF9E9, 0x193747
SEAS, SUNSET = 0x18A696, 0xFF754A
RACE_Y = (171, 286)
METER_X = (238, 530)
FINISH_X, FINISH_Y = 574, 168
START_MS = 250


def blend(a, b, u):
    return sum(round((a >> k & 255) * (1-u) + (b >> k & 255) * u) << k for k in (0, 8, 16))


class Canvas:
    """Draw at twice the delivery resolution. FFmpeg area-samples the final frame."""

    def __init__(self, backing=None):
        self.rgb = bytearray(backing if backing is not None else W * H * 3 * SCALE**2)

    def span(self, y, left, right, color):
        left, right = max(0, round(left)), min(SCALE * W, round(right))
        if left < right and 0 <= y < SCALE * H:
            i = (y * W * SCALE + left) * 3
            self.rgb[i:i + 3 * (right-left)] = color.to_bytes(3, "big") * (right-left)

    def rect(self, x, y, w, h, color, r=0):
        x, y, w, h, r = (round(n * SCALE) for n in (x, y, w, h, min(r, w/2, h/2)))
        for v in range(h):
            d = max(0, r - min(v, h-1-v) - .5)
            inset = r - sqrt(r*r - d*d) if d else 0
            self.span(y+v, x+inset, x+w-inset, color)

    def dot(self, x, y, r, color):
        self.rect(x-r, y-r, 2*r, 2*r, color, r)

    def poly(self, points, color):
        """Even-odd fill at row centres, including concave silhouettes."""
        edges = {}
        for (x, y), (u, v) in zip(points, points[1:] + points[:1]):
            if y > v:
                x, y, u, v = u, v, x, y
            for j in range(round(y*SCALE), round(v*SCALE)):
                pos = x*SCALE + (j+.5-y*SCALE) * (u-x) / (v-y)
                edges.setdefault(j, []).append(pos)
        for j, xs in edges.items():
            xs.sort()
            for a, b in zip(xs[::2], xs[1::2]):
                self.span(j, a, b, color)

    def pen(self, points, color, width):
        r = width / 2
        for x, y in points:
            self.dot(x, y, r, color)
        for (x, y), (u, v) in zip(points, points[1:]):
            s = r / hypot(u-x, v-y)
            dx, dy = (y-v)*s, (u-x)*s
            self.poly([(x+dx, y+dy), (x-dx, y-dy), (u-dx, v-dy), (u+dx, v+dy)], color)

    def title(self, text, cx, cy, color, size=42):
        for i, char in enumerate(text):
            x = cx + (i - len(text)/2) * (size+5)
            for stroke in LETTERS[char]:
                points = [(x+a*size/32, cy+(b-16)*size/32) for a, b in zip(stroke[::2], stroke[1::2])]
                self.pen(points, color, size/10.5)


# Hand-lettered strokes on a square grid, used only for the short prompts below.
LETTERS = {
    "谁": [(4, 3, 8, 7), (2, 12, 7, 12, 7, 26, 11, 22), (16, 2, 13, 8, 10, 13), (14, 8, 14, 30),
           (22, 2, 24, 6), (15, 9, 30, 9), (22, 9, 22, 28), (15, 15, 29, 15), (15, 21, 29, 21), (14, 28, 30, 28)],
    "先": [(9, 4, 7, 9, 4, 13), (8, 9, 27, 9), (16, 2, 16, 16), (2, 16, 30, 16),
           (12, 16, 11, 22, 8, 26, 3, 29), (20, 16, 20, 26, 21, 28, 28, 28, 30, 24)],
    "到": [(2, 5, 18, 5), (10, 5, 4, 15, 16, 13), (13, 10, 18, 16), (11, 16, 11, 27),
           (4, 21, 17, 21), (2, 29, 19, 26), (22, 7, 22, 22), (29, 2, 29, 28, 27, 30, 24, 29)],
    "？": [(6, 9, 7, 6, 11, 4, 17, 4, 21, 6, 22, 10, 21, 13, 15, 17, 14, 20), (14, 26, 14, 27)],
    "再": [(2, 4, 30, 4), (16, 4, 16, 22), (6, 30, 6, 10, 26, 10, 26, 28, 25, 29, 21, 29),
           (7, 16, 25, 16), (2, 22, 30, 22)],
    "看": [(26, 2, 17, 4, 5, 5), (5, 9, 27, 9), (2, 14, 30, 14), (15, 5, 13, 11, 9, 17, 2, 23),
           (10, 30, 10, 18, 26, 18, 26, 30), (11, 22, 25, 22), (11, 26, 25, 26), (10, 30, 26, 30)],
    "一": [(2, 16, 30, 16)],
    "次": [(3, 5, 9, 10), (3, 27, 10, 17), (17, 2, 14, 9, 11, 14), (15, 8, 30, 8, 27, 14),
           (21, 13, 20, 19, 17, 24, 11, 29), (21, 15, 24, 23, 30, 29)],
    "听": [(3, 24, 3, 7, 11, 7, 11, 23, 3, 23), (28, 3, 17, 6, 17, 17, 16, 24, 13, 29),
           (18, 13, 30, 13), (25, 13, 25, 30)],
    "终": [(8, 3, 2, 14, 9, 13), (11, 9, 3, 22, 11, 20), (2, 29, 11, 26),
           (19, 2, 16, 8, 13, 12), (17, 6, 28, 6, 22, 14, 17, 17, 13, 19),
           (16, 9, 23, 15, 30, 18), (19, 20, 25, 23), (16, 26, 27, 30)],
    "点": [(15, 2, 15, 13), (15, 7, 28, 7), (6, 13, 26, 13, 26, 21, 6, 21, 6, 13),
           (6, 25, 2, 30), (12, 25, 13, 30), (19, 25, 21, 30), (26, 25, 30, 30)],
    "两": [(2, 4, 30, 4), (4, 30, 4, 11, 28, 11, 28, 29, 24, 29),
           (12, 5, 12, 15, 10, 21, 7, 25), (12, 17, 16, 22),
           (20, 5, 20, 15, 19, 20, 15, 26), (20, 17, 25, 24)],
    "边": [(4, 3, 9, 8), (2, 14, 8, 14, 8, 24, 2, 29), (8, 24, 14, 28, 20, 29, 30, 29),
           (12, 10, 28, 10, 27, 21, 25, 24, 21, 23), (20, 2, 19, 14, 16, 20, 12, 24)],
    "等": [(7, 2, 2, 9), (6, 5, 14, 5), (9, 6, 11, 9), (20, 2, 16, 8), (19, 5, 30, 5),
           (24, 6, 26, 9), (16, 10, 16, 17), (6, 13, 26, 13), (2, 17, 30, 17),
           (4, 22, 28, 22), (22, 18, 22, 29, 18, 29), (9, 25, 12, 28)],
    "多": [(14, 2, 10, 6, 4, 9), (12, 4, 24, 4, 18, 10, 11, 14, 2, 16), (10, 9, 14, 12),
           (21, 13, 16, 18, 9, 21), (18, 16, 29, 16, 24, 23, 16, 28, 5, 30), (14, 22, 18, 26)],
    "久": [(13, 2, 9, 11, 4, 17), (11, 8, 23, 8, 18, 18, 11, 26, 3, 30),
           (18, 17, 23, 24, 30, 29)],
    "灯": [(9, 3, 9, 17, 7, 24, 2, 30), (2, 10, 4, 17), (14, 9, 10, 15), (9, 20, 15, 27),
           (15, 5, 30, 5), (23, 5, 23, 28, 22, 30, 17, 29)],
    "光": [(16, 2, 16, 15), (5, 5, 10, 11), (27, 5, 22, 11), (2, 15, 30, 15),
           (12, 15, 11, 22, 8, 26, 3, 29), (20, 15, 20, 27, 21, 29, 28, 29, 30, 24)],
    "色": [(12, 2, 8, 7, 3, 11), (10, 5, 22, 5, 16, 12), (7, 12, 26, 12, 26, 20, 7, 20),
           (16, 12, 16, 20), (7, 12, 7, 27, 9, 29, 27, 29, 30, 24)],
    "彩": [(18, 3, 11, 5, 3, 6), (3, 10, 5, 13), (9, 9, 11, 12), (18, 8, 15, 13),
           (2, 18, 18, 18), (10, 15, 10, 30), (9, 18, 6, 23, 2, 27), (11, 19, 17, 24),
           (29, 3, 21, 10), (29, 12, 25, 16, 20, 19), (30, 20, 25, 25, 17, 30)],
}


def token(c, x, y, index, r):
    """A round sea-green bead and a coral kite. Each has a distinct silhouette in gray."""
    if not index:
        c.dot(x, y, r, 0x09545C)
        c.dot(x, y-r*.08, r*.87, SEAS)
        c.dot(x-r*.14, y-r*.23, r*.65, 0x31D9B1)
        c.dot(x-r*.32, y-r*.44, r*.20, PAPER)
        c.dot(x+r*.08, y-r*.56, r*.09, PAPER)
    else:
        c.poly([(x-r, y), (x, y-r), (x+r, y), (x, y+r)], 0x9E3740)
        d = .86*r
        c.poly([(x-d, y), (x, y-d), (x+d, y), (x, y+d)], SUNSET)
        c.poly([(x-d, y), (x, y-d), (x, y)], 0xFFD189)
        c.poly([(x+d, y), (x, y+d), (x, y)], 0xD94843)
        c.poly([(x-d*.7, y-d*.08), (x-d*.12, y-d*.65), (x-d*.13, y-d*.4)], PAPER)


def beacon(c, x, y, index, since):
    c.dot(x, y, 21, 0x2B4359)
    c.dot(x, y, 17, 0x465A72)
    if since < 0:
        c.dot(x, y, 8, 0x9CAFC0)
        return
    c.dot(x, y, 17, 0xFFCA58)
    c.dot(x, y, 12, PAPER)
    if since < 250:
        offset = since / 35
        for i in range(8):
            angle = i*pi/4
            c.pen([(x+r*cos(angle), y+r*sin(angle)) for r in (23+offset, 32)], 0xFFB634, 4)
    else:
        token(c, x, y, index, 11)


def sky(c, top, bottom):
    for j in range(H*SCALE):
        c.span(j, 0, W*SCALE, blend(top, bottom, min(1, j / (H*SCALE*.78))))


def terrain(c, ridges, colors):
    for line, color in zip(ridges, colors):
        c.poly([(0, H), *line, (W, H)], color)


# The palette belongs to the setting. It never encodes which object is ahead.
SCENES = {
    "focus":   (0x8DDADE, 0xFFE6AD, 0x72B79E, 0x458F7C, 0x175E5D),
    "guide":   (0x97CAE6, 0xFFE7AF, 0x829CCC, 0x567EB1, 0x355E8C),
    "elide":   (0xFFB886, 0xFFE9AE, 0xE8966A, 0xC36251, 0x713E57),
    "reveal":  (0x9EDBFF, 0xFFF1C1, 0x71BABF, 0x3D95A1, 0x175573),
    "corners": (0xC4BDF6, 0xFFE2D7, 0xBC93B4, 0x996A99, 0x523665),
    "dip":     (0xFC9E8C, 0xFFDA95, 0xCD7887, 0x975979, 0x3D365F),
    "duck":    (0xA6E2BE, 0xF6EFC0, 0x90C480, 0x58976C, 0x276565),
    "isolate": (0xF9DA79, 0xF7F1DA, 0x81BCB1, 0x4C938A, 0x2B565D),
}


def course(c, scene):
    top, bottom, ridge, hill, front = scene
    sky(c, top, bottom)
    c.dot(143, 91, 60, blend(bottom, PAPER, .35))
    c.dot(143, 91, 46, 0xFFF9D5)
    for x, y, r in ((52, 104, 15), (655, 76, 19), (208, 54, 9)):
        c.rect(x-2*r, y, 4*r, r, PAPER, r/2)
        for dx, dy, size in ((-.9, .1, .6), (0, -.22, .9), (1, .25, .55)):
            c.dot(x+dx*r, y+dy*r, r*size, PAPER)
    terrain(c, [
        [(0, 116), (96, 77), (202, 143), (300, 122), (448, 176), (580, 124), (684, 96), (768, 129)],
        [(0, 163), (88, 124), (196, 204), (402, 178), (556, 141), (643, 182), (768, 136)],
        [(0, 297), (130, 350), (304, 366), (565, 355), (680, 330), (768, 279)]],
        [ridge, hill, front])
    for x, y, h in ((22, 182, 66), (53, 185, 80), (90, 177, 47), (714, 173, 46), (752, 172, 94),
                    (25, 363, 88), (720, 355, 83), (754, 366, 120), (65, 390, 71)):
        c.rect(x-3, y-22, 6, 40, front)
        for i in (0, 1):
            c.poly([(x, y-h+i*h*.28), (x+h*.30, y-18+i*14), (x-h*.30, y-18+i*14)], front)
    for x, y in ((96, 374), (166, 391), (340, 391), (592, 390), (681, 362), (520, 369)):
        c.pen([(x-9, y-9), (x, y), (x+8, y-15)], hill, 4)
    for cy in RACE_Y:
        c.rect(49, cy-42, 670, 94, 0x243E4B, 45)
        c.rect(49, cy-46, 670, 90, PAPER, 45)
        c.rect(68, cy-32, 544, 64, 0xE1E9DC, 28)
        for x in range(100, 538, 32):
            c.rect(x, cy-2, 16, 4, 0xB4C5BC, 2)
        for i in range(2):
            for j in range(8):
                c.rect(FINISH_X+10*i, cy-40+j*10, 10, 10, INK if (i+j)%2 else 0xFFFFFF)
    c.rect(FINISH_X-2, 95, 4, 31, INK)
    c.poly([(FINISH_X+2, 95), (FINISH_X+34, 103), (FINISH_X+2, 113)], 0xE83D4E)


def night(c, scene):
    top, _, ridge, hill, front = scene
    sky(c, blend(0x080D2C, front, .35), blend(0x443D98, hill, .58))
    rng = random.Random(82)
    for _ in range(105):
        x, y = rng.randrange(W), rng.randrange(285)
        if y < 93 and 225 < x < 540:
            continue
        rad = rng.choice((.6, 1, 1.5, 2))
        c.dot(x, y, rad, blend(top, PAPER, .65))
        if rad == 2:
            c.rect(x-5, y-.5, 10, 1, PAPER)
            c.rect(x-.5, y-5, 1, 10, PAPER)
    c.dot(102, 90, 41, 0xFFF3C4)
    c.dot(119, 77, 37, blend(0x080D2C, front, .49))
    terrain(c, [
        [(0, 203), (111, 140), (230, 281), (380, 212), (512, 270), (650, 125), (768, 216)],
        [(0, 290), (156, 206), (314, 298), (467, 237), (670, 311), (768, 245)],
        [(0, 286), (175, 367), (314, 349), (438, 352), (610, 360), (768, 291)]],
        [blend(front, ridge, .50), front, blend(front, 0x050D27, .6)])
    for x in range(50, 735, 34):
        c.rect(x, 380+rng.randrange(45), rng.randrange(15, 48), 3, front, 1)
    for cx in METER_X:
        c.rect(cx-58, FINISH_Y-6, 116, 188, 0x132442, 20)
        for y in range(FINISH_Y+6, 341, 14):
            c.rect(cx-46, y, 92, 9, 0x334869, 4)
        c.rect(cx-71, FINISH_Y-2, 142, 4, PAPER, 2)
    for x in range(METER_X[0]+78, METER_X[1]-78, 18):
        c.rect(x, FINISH_Y-1, 10, 2, PAPER, 1)


def prompt(c, material, method, text, winner=None):
    light = material == "race"
    ink = INK if light else PAPER
    if winner is None:
        c.title(text, 384, 54, ink)
    else:
        token(c, 319, 54, winner, 25)
        c.title(text, 423, 54, ink)
    if method == "duck":
        for x in (258, 510):
            for i, h in enumerate((8, 19, 32, 19, 8)):
                c.rect(x+i*8-18, 54-h/2, 4, h, ink, 2)


@lru_cache(maxsize=4)
def backdrop(material, method, replay, opening="先看一次", winner=None):
    c = Canvas()
    (course if material == "race" else night)(c, SCENES[method])
    text = ("再听一次" if method == "duck" else "再看一次") if replay else opening
    prompt(c, material, method, text if winner is None else "先到", winner)
    return bytes(c.rgb)


def marker(material, index):
    return (662, RACE_Y[index]) if material == "race" else (METER_X[index], 122)


def draw(material, method, times, ms, replay_ms, opening):
    replay = ms >= replay_ms
    elapsed = ms - replay_ms if replay else ms
    c = Canvas(backdrop(material, method, replay, opening))
    for index, t in enumerate(times):
        p = max(0, (elapsed-START_MS) / (t-START_MS))
        color = (SEAS, SUNSET)[index]
        if material == "race":
            r = 24 if not index else 28
            x = 116 + round((FINISH_X-r-116)*min(p, 1))
            if p > 1:
                x += round(43*min((elapsed-t)/150, 1))
            c.rect(95, RACE_Y[index]-7, x-95, 14, blend(color, PAPER, .35), 7)
            if START_MS < elapsed < t+150:
                for i in (0, 1):
                    c.rect(x-51+i*6, RACE_Y[index]-17+i*32, 18, 4, color, 2)
            token(c, x, RACE_Y[index], index, r)
        else:
            r = 21 if not index else 24
            x = METER_X[index]
            y = 317 - round((317-FINISH_Y-r)*min(p, 1))
            for j in range(330, y, -14):
                c.rect(x-46, j, 92, 9, blend(color, PAPER, .22), 4)
            token(c, x, y, index, r)
        beacon(c, *marker(material, index), index, elapsed-t)
    return c.rgb


def panel(path, material, method, winner):
    """A replacement heading or a matte matching the actual track and lamp silhouette."""
    height = TITLE_H
    if method == "focus":
        c = Canvas()
        c.rect(0, 0, W, TITLE_H, INK if material == "race" else 0x151A36)
        c.title("再看", 345, 45, PAPER, 36)
        token(c, 430, 45, winner, 24)
        pixels = c.rgb
    elif method == "isolate":
        c = Canvas()
        height = H
        x, y = marker(material, winner)
        if material == "race":
            c.rect(49, y-46, 670, 90, 0xFFFFFF, 45)
        else:
            c.dot(x, y, 36, 0xFFFFFF)
            c.rect(x-58, FINISH_Y-6, 116, 188, 0xFFFFFF, 20)
        pixels = c.rgb
    else:
        pixels = backdrop(material, method, True, winner=winner)
    width, height = W*SCALE, height*SCALE
    path.write_bytes(f"P6\n{width} {height}\n255\n".encode() + pixels[:width*height*3])
