#!/usr/bin/env python3
"""
maze_forge.py - the board workshop: makes the maze boards after the drawn ones.

    python firmware/tools/maze_forge.py            # candidates, robot, sheets
    python firmware/tools/maze_forge.py --write    # the same, then MazePack.*
    python firmware/tools/maze_forge.py --themes   # check the maze colours

Random mazes look random. The hand-drawn boards work because each one is about
something (a snail, a moat, a pinball table), so this does the same: every
family below is one drawing idea, and chance only varies it. Then:

  1. Draw thousands of candidates. Holes go where a player overshoots: past a
     corner, at the end of a dead end, beside the lane. Symmetric boards get
     their holes in symmetric sets.
  2. Let the robot play them: maze_check.cpp, the real MazeGame physics. No
     hole-free clear, no board. The shaky pilot's falls grade the difficulty.
  3. Keep the best, but only boards that look different from every drawn board
     and from each other, a share per family.
  4. Lay them out in chapters of 50: every chapter has every kind of board, no
     two of a kind in a row, harder as it goes, and a picture to finish on.
     The very last board is drawn by hand (FINALE).

Look at the contact sheets (sheet_*.png in --out) before --write; --reject
leaves boards out by id. The same --seed always gives the same boards. Changing
the set after release would move players' best times to other boards: only
ever do that together with a progress reset.
"""
import argparse, math, os, pickle, random, re, subprocess, tempfile
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import numpy as np

W, H = 20, 14
FW = Path(__file__).resolve().parent.parent
SIM = FW / "sim"
D4 = ((1, 0), (-1, 0), (0, 1), (0, -1))

# ---------------------------------------------------------------- grid helpers

def new(fill=' '):
    return [['#' if r in (0, H-1) or c in (0, W-1) else fill for c in range(W)] for r in range(H)]

def inside(c, r): return 1 <= c <= W-2 and 1 <= r <= H-2
def put(g, c, r, ch):
    if inside(c, r): g[r][c] = ch
def rect(g, c0, r0, c1, r1, ch):
    for r in range(r0, r1+1):
        for c in range(c0, c1+1): put(g, c, r, ch)
def cells(ch, g): return [(c, r) for r in range(H) for c in range(W) if g[r][c] == ch]
def find(g, ch):
    l = cells(ch, g)
    return l[0] if l else None
def free(g, c, r): return g[r][c] in ' SG'

def flood(g, s, through='SG '):
    dist, prev, q = {s: 0}, {s: None}, deque([s])
    while q:
        c, r = q.popleft()
        for dc, dr in D4:
            n = (c+dc, r+dr)
            if n not in dist and g[n[1]][n[0]] in through:
                dist[n] = dist[(c, r)]+1; prev[n] = (c, r); q.append(n)
    return dist, prev

def route(g):
    s, t = find(g, 'S'), find(g, 'G')
    if not s or not t: return []
    dist, prev = flood(g, s)
    if t not in dist: return []
    p, n = [], t
    while n: p.append(n); n = prev[n]
    return p[::-1]

def close_pockets(g):
    """Floor nobody can ever reach looks like a mistake: make it wall."""
    s = find(g, 'S') or (cells(' ', g) or [None])[0]
    if not s: return
    d, _ = flood(g, s, 'SGO ')
    shut = [x for x in cells(' ', g) if x not in d]
    for c, r in shut: g[r][c] = '#'
    return len(shut)

def biggest_region(g):
    best, seen = {}, set()
    for x in cells(' ', g):
        if x in seen: continue
        d, _ = flood(g, x); seen |= set(d)
        if len(d) > len(best): best = d
    return best

def ends(g, rng, jitter=0.12):
    """S and G far apart by the way the ball has to go, in corners if possible."""
    reg = list(biggest_region(g))
    if len(reg) < 30: return False
    def corner(x):
        walls = sum(g[x[1]+dr][x[0]+dc] == '#' for dc, dr in D4)
        return walls >= 2
    cand = [x for x in reg if corner(x)] or reg
    a = rng.choice(cand)
    for _ in range(3):
        d, _p = flood(g, a)
        b = max((x for x in cand if x in d), key=lambda x: d[x]*(1+rng.uniform(-jitter, jitter)))
        if a == b: return False
        a, b = b, a
    # Start on the left or top more often than not, like the drawn boards
    if (a[0]+a[1] > b[0]+b[1]) and rng.random() < .8: a, b = b, a
    g[a[1]][a[0]] = 'S'; g[b[1]][b[0]] = 'G'
    return True

SYM = {None: lambda c, r: [(c, r)], 'h': lambda c, r: [(c, r), (W-1-c, r)],
       'v': lambda c, r: [(c, r), (c, H-1-r)], 'r': lambda c, r: [(c, r), (W-1-c, H-1-r)]}

def holes(g, rng, n, sym=None, gap=1.5):
    """Put up to n holes where they mean something, never on the only way."""
    placed = cells('O', g)
    tries = 0
    while n > 0 and tries < 60+6*n:
        tries += 1
        p = route(g)
        if not p: return
        on = set(p); s, t = p[0], p[-1]
        score = {}
        run = 1
        for i in range(1, len(p)-1):
            d0 = (p[i][0]-p[i-1][0], p[i][1]-p[i-1][1]); d1 = (p[i+1][0]-p[i][0], p[i+1][1]-p[i][1])
            if d0 == d1: run += 1; continue
            if run >= 3:                       # overshoot this corner and you are in
                x = (p[i][0]+d0[0], p[i][1]+d0[1]); score[x] = 9
            run = 1
        for c, r in cells(' ', g):
            if (c, r) in on: continue
            k = sum(g[r+dr][c+dc] == '#' for dc, dr in D4)
            by = sum((c+dc, r+dr) in on for dc, dr in D4)
            v = (5 if k == 3 else 0) + (3 if by else 1)
            score[(c, r)] = max(score.get((c, r), 0), v)
        opts = [(x, v) for x, v in score.items() if g[x[1]][x[0]] == ' ']
        if not opts: return
        x = rng.choices([o[0] for o in opts], [o[1]**1.6 for o in opts])[0]
        grp = [y for y in set(SYM[sym](*x)) if g[y[1]][y[0]] == ' ']
        if any(max(abs(y[0]-e[0]), abs(y[1]-e[1])) <= 1 for y in grp for e in (s, t)): continue
        if any(math.dist(y, q) < gap for y in grp for q in placed): continue
        old = len(p)
        for y in grp: g[y[1]][y[0]] = 'O'
        q = route(g)
        if not q or len(q) > old+14:
            for y in grp: g[y[1]][y[0]] = ' '
            continue
        placed += grp; n -= len(grp)

def split(rng, total, n, lo=1, hi=4, mirror=False):
    """n lane widths that fill total cells with one-cell walls in between."""
    need = total-(n-1)
    for _ in range(400):
        w = [rng.randint(lo, hi) for _ in range(n)]
        if mirror: w = [w[min(i, n-1-i)] for i in range(n)]
        if sum(w) == need: return w
    return None
def spans(w):
    out, x = [], 1
    for k in w: out.append((x, x+k-1)); x += k+1
    return out

# -------------------------------------------------------------------- pictures
# Drawn by hand. '.' = floor, '#' = wall, 'O' = hole, G = the goal goes here.
PICTURES = {
"Space Invader": """
..#......#..
...#....#...
..########..
.##O####O##.
############
#.########.#
#.#......#.#
...##..##...""",
"Copycat": """
#..........#
##........##
###......###
############
##O######O##
############
#####OO#####
.##########.
..########..""",
"Numbskull": """
..########..
.##########.
############
##OO####OO##
##OO####OO##
#####OO#####
.##########.
..##.##.##..
..##.##.##..""",
"Heartbreaker": """
.####...####.
##..##.##..##
#....###....#
#.....#.....#
#...........#
##....G....##
.##.......##.
..##.....##..
...##...##...
....##.##....""",
"Home Sweet Home": """
.....####.....
...########...
.############.
##############
.#..........#.
.#.###..###.#.
.#.#O#..#O#.#.
.#....G.....#.
.#####..#####.""",
"Lift Off": """
....##....
...####...
..######..
..##OO##..
..##OO##..
..######..
.########.
##########
##.####.##
...OOOO...""",
"King of the Hill": """
#.....##.....#
##...####...##
###.######.###
##############
##O###OO###O##
##############
..............
##############""",
"Toadstool": """
...########...
.####OO######.
###########O##
##O###########
#######OO#####
.############.
....#....#....
...##..G.##...
...#......#...
...###..###...""",
"Skeleton Key": """
..#####.........
.##...##........
##.....#########
#..G...........#
##.....###.##.##
.##...##.#.##.#.
..#####.........""",
"Anchors Aweigh": """
....####....
....#OO#....
....####....
..########..
.....##.....
#....##....#
##...##...##
.##..##..##.
..########..
....####....""",
"Big Fish": """
....#######....#
..###########.##
.##O############
###############.
.###############
..###########.##
....#######....#""",
"O Tannenbaum": """
......##......
....##O###....
...########...
.....####.....
...###O####...
..##########..
....######....
..###O###O##..
.############.
......##......""",
"Coffee Break": """
...O..O..O......
..O..O..O.......
................
##.........####.
#..........#..#.
#..........#..#.
#....G.....####.
##........##....
.##########.....""",
"Kubi Says Hi": """
################
#..............#
#..OO......OO..#
#..OO......OO..#
#......G.......#
#..#........#..#
#..##########..#
#..............#
######....######""",
"Flat Battery": """
###############.
#.............#.
#.##..........##
#.##........G.##
#.##..........##
#.............#.
#####...#######.""",
"Chomp": """
...######.......
..########......
.####O###.......
.#######........
.#####..O..O..O.
.#####..........
.#######........
.#########......
..########......
...######.......""",
"Lucky Five": """
############
#OO######OO#
#OO######OO#
############
#####OO#####
#####OO#####
############
#OO######OO#
#OO######OO#
############""",
"Rainy Day": """
....######....
..##########..
.############.
##############
#..#..##..#..#
......##......
......##......
...O..##..O...
...##.##......
....###.......""",
"Man Overboard": """
......##......
.....###.#....
....####.##...
...#####.###..
..######.####.
......##......
##############
.############.
..##########..
O...O....O...O""",
"Sunday Drive": """
....#######.....
...##..#..##....
..##...#...##...
###############.
################
###OO######OO###
...OO......OO...""",
"Knight's Castle": """
#.#.#....#.#.#
#####....#####
.###......###.
.############.
.####....####.
.###..G...###.
.###......###.
.####....####.
.####....####.""",
"Eight Legs": """
#..#......#..#
.#..#....#..#.
..#.######.#..
...########...
####O####O####
...########...
..#.######.#..
.#..#....#..#.
#..#......#..#""",
"Night Owl": """
#..........#
##.######.##
############
#OO##..##OO#
#OO##..##OO#
#####..#####
.##########.
.####..####.
..########..
...##..##...""",
"Hold the Phone": """
..##########..
..#........#..
..#........#..
..#...G....#..
..#........#..
..#........#..
..#........#..
..####..####..
..####O.####..
..####..####..""",
"Butterfly": """
####........####
#..##.#..#.##..#
#.O.##.##.##.O.#
#....######....#
.##...####...##.
.##...####...##.
#....######....#
#.O.##.##.##.O.#
#..##..##..##..#
####........####""",
"Hungry Snake": """
.#############..
.##.........##..
.##.#######.##..
.##.##...##.....
.##.##.#.#######
.##.##.#......##
.##.##.######.##
.##....##..##.##
.########..##G##
...........#####""",
"Slow and Steady": """
......######......
....###O##O###....
...############.##
..##O##O##O##O####
..##############O#
.#################
...##......##.....
...##......##.....""",
"Bubbles": """
...####.........
..#....#...####.
.#......#.#....#
.#......#.#....#
.#......#.#....#
..#....#...##.#.
...#.##.....#.#.
.....G..........
..###...###.....
..#O#...#O#.....
..###...###.....""",
"Off the Hook": """
.......###....
.......#.#....
.......###....
........##....
........##....
##......##....
###.....##....
.##.....##....
.###...###....
..#######.....
....###.......""",
"Say Cheese": """
...###........
##############
#............#
#...######...#
#..##....##..#
#..#..G...#..#
#..##....##..#
#...##..##...#
#............#
#####..#######""",
"Rubber Duck": """
....#####.......
...##O####......
######.###......
.#########......
....#####.....##
...############.
..#############.
..#####OO#####..
...##########...
....########....""",
"Dino Crossing": """
.........######
.........#O####
.........######
#.......####...
##.....######..
####.######.#..
##########.....
.#########.....
...##..##......
...#...#.......
...##..##......""",
"Table for Two": """
################
################
..##........##..
..##..O..O..##..
..##........##..
..##...##...##..
..##..####..##..
..##...##...##..""",
"Tea Party": """
.....####.......
....##..##....#.
..#########..##.
##############..
#..#########....
#..#########....
##.########.....
.#########......
...######.......""",
"Windmill": """
##.........##
.##.......##.
..##.....##..
...##...##...
....##.##....
.....###.....
....##.##....
...##...##...
..##.###.##..
.##..###..##.
##...###...##""",
"Dumbbell": """
###..........###
###..........###
####........####
################
################
####........####
###..........###
###..........###""",
"Snowed In": """
....######....
...##O##O##...
...########...
....##OO##....
...########...
..####O#####..
.############.
.#####O#####..
.############.
...########...""",
"Bat Cave": """
#......##......#
##....####....##
###..######..###
####.#O##O#.####
################
################
##.##.####.##.##
#...#..##..#...#""",
"Hourglass Figure": """
############
.#........#.
.#........#.
..##....##..
....#..#....
....#..#....
..##....##..
.#........#.
.#...G....#.
####..######""",
"Mind the Tail": """
...........##...
..........#..#..
.............#..
..########..##..
.###########.#..
###O#########...
############....
##.##..##.##....
...##..##.......""",
"Crab Walk": """
###..........###
#..#........#..#
#.............#.
.##.########.##.
..############..
.####O####O####.
..############..
.##.########.##.
##..#..##..#..##""",
"Jack O'Lantern": """
.......##.......
......##........
..############..
.####O####O####.
.###OOO##OOO###.
.##############.
.##O########O##.
.###OOOOOOOO###.
..############..""",
"Little Cactus": """
.....###......
.....###...##.
.##..###...##.
.##..###...##.
.##..#######..
.#######......
...#####......
.....###......
.....###......
..#########...""",
"Star Struck": """
......##......
.....####.....
.....####.....
##############
..##########..
...########...
...########...
..####..####..
..##......##..
.#..........#.""",
"High Voltage": """
.......####.
.....####...
...####.....
.#########..
.....####...
...####.....
.#######....
...###......
..##........
.#..........""",
"Loading Bar": """
################
#..............#
#.##.##.##.....#
#.##.##.##..G..#
#.##.##.##.....#
#..............#
######..########""",
}

def picture(rng, name):
    art = [l for l in PICTURES[name].split('\n') if l]
    aw, ah = max(map(len, art)), len(art)
    g = new()
    c0 = rng.randint(1, W-1-aw) if rng.random() < .5 else (W-aw)//2
    r0 = rng.randint(1, H-1-ah)
    if rng.random() < .5 and 'G' not in ''.join(art): art = [l.ljust(aw, '.')[::-1] for l in art]
    goal = None
    for r, l in enumerate(art):
        for c, ch in enumerate(l):
            if ch == 'G': goal = (c0+c, r0+r)
            elif ch != '.': put(g, c0+c, r0+r, ch)
    # Tie the picture to the frame so the way leads round it, not past it
    for _ in range(rng.randint(1, 3)):
        edge = rng.choice('LRTB')
        if edge in 'LR':
            r = rng.randint(1, H-2); c = 1 if edge == 'L' else W-2; d = (1 if edge == 'L' else -1, 0)
        else:
            c = rng.randint(1, W-2); r = 1 if edge == 'T' else H-2; d = (0, 1 if edge == 'T' else -1)
        line = []
        while inside(c, r) and g[r][c] == ' ' and (c, r) != goal: line.append((c, r)); c += d[0]; r += d[1]
        if inside(c, r) and g[r][c] == '#' and len(line) <= 7:
            for x in line: g[x[1]][x[0]] = '#'
    # A few posts in the open sky
    for _ in range(rng.randint(0, 5)):
        c, r = rng.randint(2, W-3), rng.randint(2, H-3)
        if all(g[r+j][c+i] == ' ' for i in (-1, 0, 1) for j in (-1, 0, 1)) and (c, r) != goal: g[r][c] = '#'
    if goal:
        d, _ = flood(g, goal)
        far = [x for x in d if sum(g[x[1]+j][x[0]+i] == '#' for i, j in D4) >= 2]
        if not far: return None
        s = max(far, key=lambda x: d[x]*rng.uniform(.85, 1.1))
        if s == goal: return None
        g[goal[1]][goal[0]] = 'G'; g[s[1]][s[0]] = 'S'
    elif not ends(g, rng): return None
    holes(g, rng, rng.randint(4, 12))
    return g

GLYPH = {
'K': "#.#|#.#|##.|#..|##.|#.#|#.#", 'U': "#.#|#.#|#.#|#.#|#.#|#.#|###", 'B': "##.|#O#|#O#|##.|#O#|#O#|##.",
'I': "###|.#.|.#.|.#.|.#.|.#.|###", 'A': "###|#O#|#O#|###|#.#|#.#|#.#", 'X': "#.#|#.#|.#.|.#.|.#.|#.#|#.#",
'E': "###|#..|#..|##.|#..|#..|###", 'L': "#..|#..|#..|#..|#..|#..|###", 'O': "###|#O#|#O#|#O#|#O#|#O#|###",
'C': "###|#..|#..|#..|#..|#..|###", 'H': "#.#|#.#|#.#|###|#.#|#.#|#.#", 'P': "###|#O#|#O#|###|#..|#..|#..",
'S': "###|#..|#..|###|..#|..#|###", 'T': "###|.#.|.#.|.#.|.#.|.#.|.#.", 'Y': "#.#|#.#|#.#|###|.#.|.#.|.#.",
'D': "##.|#O#|#O#|#O#|#O#|#O#|##.", 'Z': "###|..#|..#|.#.|#..|#..|###", 'F': "###|#..|#..|##.|#..|#..|#..", 'N': "#.#|###|###|###|#.#|#.#|#.#",
}
WORDS = {"Kubi Was Here": "KUBI", "Ask Axel": "AXEL", "Ouch!": "OUCH", "Oops": "OOPS", "Don't Tilt": "TILT",
         "Send Help": "HELP", "Top Secret": "SHHH",
         "All Together": "BLOB", "Cheeky": "PSST", "Not Today": "NOPE", "Fetch!": "BALL", "Loose Screw": "BOLT", "Pancake": "FLIP",
         "Bookworm": "BOOK", "Out Cold": "COLD", "Tick Tock": "TOCK", "Lights Out": "BULB", "Fast Asleep": "ZZZZ", "Loophole": "LOOP", "In the Cube": "CUBE"}

def word(rng, name):
    g = new(); text = WORDS[name]
    gap = 1; c = (W-(len(text)*3+(len(text)-1)*gap))//2 + rng.randint(-1, 1)
    r0 = rng.randint(3, 4)
    up = rng.random() < .5
    for i, ch in enumerate(text):
        for r, l in enumerate(GLYPH[ch].split('|')):
            for k, x in enumerate(l):
                if x != '.': put(g, c+k, r0+r, x)
        # Hang letters from the ceiling and stand them on the floor in turn
        m = c + (0 if GLYPH[ch][0] == '#' else 1)
        rows = range(1, r0) if (i % 2 == 0) == up else range(r0+7, H-1)
        if rng.random() < .85:
            for r in rows: put(g, m, r, '#')
        c += 3+gap
    if not ends(g, rng, .05): return None
    holes(g, rng, rng.randint(4, 9))
    return g

# -------------------------------------------------------------------- families

def f_mansion(rng):
    """Rooms of uneven sizes joined by doors; mirrored half the time."""
    mir = rng.random() < .5
    nc, nr = rng.choice([(4, 3), (5, 3), (3, 3), (4, 4)])
    a, b = split(rng, 18, nc, 2, 6, mir), split(rng, 12, nr, 1, 5)
    if not a or not b: return None
    cs, rs = spans(a), spans(b); g = new('#')
    for x in cs:
        for y in rs: rect(g, x[0], y[0], x[1], y[1], ' ')
    seen, edges = {(0, 0)}, []
    while len(seen) < nc*nr:
        i, j = rng.choice(sorted(seen)); di, dj = rng.choice(D4); n = (i+di, j+dj)
        if 0 <= n[0] < nc and 0 <= n[1] < nr and n not in seen: seen.add(n); edges.append(((i, j), n))
    for _ in range(rng.randint(0, 2)):
        i, j = rng.randrange(nc-1), rng.randrange(nr); edges.append(((i, j), (i+1, j)))
    for (i, j), (k, l) in edges:
        if j == l:
            c = cs[min(i, k)][1]+1; r = rng.randint(*rs[j]); put(g, c, r, ' ')
        else:
            r = rs[min(j, l)][1]+1; c = rng.randint(*cs[i]); put(g, c, r, ' ')
    for x in cs:
        for y in rs:
            if x[1]-x[0] >= 4 and y[1]-y[0] >= 2 and rng.random() < .6:
                put(g, (x[0]+x[1])//2, (y[0]+y[1])//2, '#')
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(8, 18)); return g

def f_hedge(rng):
    """A garden maze with uneven lanes, symmetric like a planted one."""
    sym = rng.choice(['h', 'r', 'h', None])
    nc, nr = rng.choice([(6, 4), (7, 5), (6, 5), (8, 5), (7, 4)])
    a, b = split(rng, 18, nc, 1, 3, sym in ('h', 'r')), split(rng, 12, nr, 1, 3, sym == 'r')
    if not a or not b: return None
    cs, rs = spans(a), spans(b); g = new('#')
    for x in cs:
        for y in rs: rect(g, x[0], y[0], x[1], y[1], ' ')
    links, stack, seen = set(), [(0, 0)], {(0, 0)}
    def mate(e):
        f = (lambda p: (nc-1-p[0], p[1])) if sym == 'h' else (lambda p: (nc-1-p[0], nr-1-p[1]))
        return frozenset(map(f, e))
    while stack:
        i, j = stack[-1]
        o = [(i+x, j+y) for x, y in D4 if 0 <= i+x < nc and 0 <= j+y < nr and (i+x, j+y) not in seen]
        if not o: stack.pop(); continue
        n = rng.choice(o); seen.add(n); stack.append(n); e = frozenset([(i, j), n])
        if sym and (min(i, n[0]) < (nc+1)//2 if sym == 'h' else True) or not sym:
            links.add(e)
            if sym: links.add(mate(e))
    for e in links:
        (i, j), (k, l) = sorted(e)
        if j == l: rect(g, cs[i][1]+1, rs[j][0], cs[i][1]+1, rs[j][1], ' ')
        else: rect(g, cs[i][0], rs[j][1]+1, cs[i][1], rs[j][1]+1, ' ')
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(6, 14), sym if rng.random() < .6 else None); return g

def f_river(rng, sea='#'):
    """A channel that wanders from bank to bank, with islands."""
    g = new(sea)
    n = rng.randint(4, 6); vert = rng.random() < .25; pts = []
    for i in range(n):
        t = i/(n-1)
        if vert: pts.append((3 if i % 2 else 16, 2+t*9))
        else: pts.append((2.5+t*14, 3 if i % 2 else 10))
    pts = [(x+rng.uniform(-1.2, 1.2), y+rng.uniform(-1, 1)) for x, y in pts]
    if rng.random() < .5: pts = [(W-1-x, y) for x, y in pts]
    rad = rng.uniform(1.0, 1.5)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        for k in range(61):
            t = k/60; x, y = x0+(x1-x0)*t, y0+(y1-y0)*t
            for c in range(1, W-1):
                for r in range(1, H-1):
                    if math.dist((c, r), (x, y)) <= rad: g[r][c] = ' '
    ls = [tuple(max(1, min(m, round(v))) for v, m in zip(p, (W-2, H-2))) for p in (pts[0], pts[-1])]
    if any(g[y][x] != ' ' for x, y in ls) or ls[0] == ls[1]: return None
    g[ls[0][1]][ls[0][0]] = 'S'; g[ls[1][1]][ls[1][0]] = 'G'
    if sea == '#':
        for _ in range(rng.randint(2, 5)):
            c, r = rng.choice(cells(' ', g)); g[r][c] = '#'
            if not route(g): g[r][c] = ' '
        holes(g, rng, rng.randint(5, 10))
    else:
        holes(g, rng, rng.randint(1, 4))
    return g
def f_lava(rng): return f_river(rng, 'O')

def shape_path(rng):
    k = rng.choice(['sine', 'spiral', 'eight', 'zig', 'loop', 'wave2'])
    P = []
    for i in range(400):
        t = i/399
        if k == 'sine': P.append((2+t*15.5, 6.5+4.2*math.sin(t*math.pi*rng_c(rng, 3, 4))))
        elif k == 'wave2': P.append((2+t*15.5, 6.5+4.5*math.sin(t*math.pi*2)*(1-.35*t)))
        elif k == 'spiral':
            a = t*math.pi*3.6; q = 1-t*.86; P.append((9.5+8*q*math.cos(a), 6.5+5.2*q*math.sin(a)))
        elif k == 'eight': a = .35+t*math.pi*1.9; P.append((9.5+7.5*math.sin(a), 6.5+4.8*math.sin(2*a)))
        elif k == 'loop': a = .4+t*math.pi*1.82; P.append((9.5+7.6*math.cos(a), 6.5+4.9*math.sin(a)))
        elif k == 'zig':
            m = 5; u = t*m; j = int(min(u, m-1e-6)); f = u-j
            P.append((2+(f if j % 2 == 0 else 1-f)*15, 2+(j+f)*9.2/m))
    return k, P
def rng_c(rng, *a):
    if not hasattr(rng, '_c'): rng._c = rng.choice(a)
    return rng._c

def f_ribbon(rng):
    """One smooth ribbon of floor drawn over a field of holes or rock."""
    if hasattr(rng, '_c'): del rng._c
    k, P = shape_path(rng); sea = rng.choice('OOO#')
    g = new(sea); rad = rng.uniform(.85, 1.15)
    if rng.random() < .5: P = [(W-1-x, y) for x, y in P]
    if rng.random() < .5: P = [(x, H-1-y) for x, y in P]
    for x, y in P:
        for c in range(1, W-1):
            for r in range(1, H-1):
                if math.dist((c, r), (x, y)) <= rad: g[r][c] = ' '
    a, b = [tuple(map(round, p)) for p in (P[0], P[-1])]
    if a == b or not (inside(*a) and inside(*b)) or g[a[1]][a[0]] != ' ' or g[b[1]][b[0]] != ' ': return None
    g[a[1]][a[0]] = 'S'; g[b[1]][b[0]] = 'G'
    if sea == '#': holes(g, rng, rng.randint(4, 8))
    elif rng.random() < .5:   # only a rim of holes, then solid rock
        for c, r in cells('O', g):
            if not any(inside(c+i, r+j) and g[r+j][c+i] in ' SG' for i in (-1, 0, 1) for j in (-1, 0, 1)): g[r][c] = '#'
    return g

def f_rings(rng):
    """Rings inside rings (square, diamond or round), a gate in each."""
    kind = rng.choice(['diamond', 'round', 'round', 'square'])
    cx, cy = 9.5+rng.choice([0, 0, -3, 3]), 6.5
    def ring(c, r):
        x, y = abs(c-cx), abs(r-cy)
        if kind == 'square': return max(x*.72, y)
        if kind == 'diamond': return x*.62+y
        return math.hypot(x*.72, y)
    g = new(); step = rng.choice([2.0, 2.3, 2.6]); off = rng.uniform(.9, 1.6)
    lv = {}
    for c in range(1, W-1):
        for r in range(1, H-1):
            q = (ring(c, r)-off)/step; f = q-math.floor(q)
            if q >= 0 and f < 1/step: g[r][c] = '#'; lv.setdefault(int(q), []).append((c, r))
    ang = rng.uniform(0, 6.28)
    for k in sorted(lv):
        ang += math.pi+rng.uniform(-.7, .7)
        for _ in range(1 if rng.random() < .75 else 2):
            tgt = (cx+20*math.cos(ang), cy+20*math.sin(ang))
            for x in sorted(lv[k], key=lambda p: abs(math.remainder(math.atan2(p[1]-cy, p[0]-cx)-math.atan2(tgt[1]-cy, tgt[0]-cx), 6.2832)))[:rng.randint(2, 3)]:
                g[x[1]][x[0]] = ' '
            ang += 2
    m = min(cells(' ', g), key=lambda p: math.dist(p, (cx, cy)))
    g[m[1]][m[0]] = 'G'
    d, _ = flood(g, m)
    if len(d) < 50: return None
    s = max((x for x in d if g[x[1]][x[0]] == ' '), key=lambda x: d[x]+rng.uniform(0, 4)); g[s[1]][s[0]] = 'S'
    holes(g, rng, rng.randint(7, 14)); return g

def f_gates(rng):
    """Walls across the way, their gaps moving like a wave."""
    g = new(); step = rng.choice([2, 3, 3, 4]); ph, am, fr = rng.uniform(0, 6), rng.uniform(2.5, 5), rng.uniform(.6, 1.6)
    wide = rng.choice([1, 2, 2, 3]); soft = rng.random() < .5
    for i, c in enumerate(range(3+rng.randint(0, 1), W-2, step)):
        y = 6.5+am*math.sin(ph+i*fr); top = max(1, min(H-1-wide, round(y-wide/2)))
        for r in range(1, H-1):
            if not top <= r < top+wide: g[r][c] = 'O' if soft and (i+r) % 3 == 0 else '#'
    if not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(5, 12)); return g

def f_cave(rng):
    """A cave: worn walls, no straight lines."""
    p = rng.uniform(.40, .47); g = new()
    for c in range(1, W-1):
        for r in range(1, H-1):
            if rng.random() < p: g[r][c] = '#'
    for _ in range(3):
        n = [row[:] for row in g]
        for c in range(1, W-1):
            for r in range(1, H-1):
                k = sum(g[r+j][c+i] == '#' for i in (-1, 0, 1) for j in (-1, 0, 1))
                n[r][c] = '#' if k >= 5 else ' '
        g = n
    reg = biggest_region(g)
    if len(reg) < 95: return None
    for x in cells(' ', g):
        if x not in reg: g[x[1]][x[0]] = '#'
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(6, 13)); return g

def f_slant(rng):
    """Slanted walls: parallel, or leaning on each other like a roof."""
    g = new(); step = rng.choice([4, 5, 6]); mode = rng.choice(['par', 'vee', 'x'])
    sl = rng.choice([1, 1, 2])
    for c in range(1, W-1):
        for r in range(1, H-1):
            cc = c if mode == 'par' else (min(c, W-1-c))
            q = (cc*1+(r//1)*sl if mode != 'x' else cc-r*sl) % (step*sl if sl > 1 else step)
            if q < sl: g[r][c] = '#'
    lines = {}
    for c, r in cells('#', g):
        if inside(c, r):
            cc = c if mode == 'par' else min(c, W-1-c)
            side = 0 if mode == 'par' else int(c >= W//2)
            lines.setdefault((side, (cc+r*sl if mode != 'x' else cc-r*sl)//(step*sl if sl > 1 else step)), []).append((c, r))
    for i, k in enumerate(sorted(lines)):
        l = sorted(lines[k], key=lambda p: p[1]); n = 2 if sl == 1 else 3
        cut = l[:n] if i % 2 else l[-n:]
        if rng.random() < .3: j = rng.randrange(max(1, len(l)-n)); cut = l[j:j+n]
        for c, r in cut: g[r][c] = ' '
    if len(biggest_region(g)) < 90 or not ends(g, rng): return None
    holes(g, rng, rng.randint(6, 13), 'h' if mode != 'par' and rng.random() < .6 else None); return g

def f_town(rng):
    """City blocks and streets, roadworks included."""
    nc, nr = rng.choice([(4, 3), (5, 3), (5, 4), (3, 3)]); a, b = split(rng, 18, nc+1, 1, 2), None
    g = new()
    xs = sorted(rng.sample(range(2, 17), nc)); 
    c = 2
    while c < W-3:
        w = rng.randint(2, 4); r = 2
        while r < H-3:
            h = rng.randint(1, 3); rect(g, c, r, min(c+w-1, W-3), min(r+h-1, H-3), '#')
            if w >= 4 and h >= 3 and rng.random() < .7: rect(g, c+1, r+1, c+w-2, r+h-2, 'O')
            r += h+rng.choice([1, 1, 2])
        c += w+rng.choice([1, 1, 2])
    for _ in range(rng.randint(4, 8)):    # roadworks: close a street
        c, r = rng.choice(cells(' ', g)); 
        if sum(g[r+j][c+i] == '#' for i, j in D4) == 2: g[r][c] = '#'
    if len(biggest_region(g)) < 80 or not ends(g, rng): return None
    holes(g, rng, rng.randint(7, 14)); return g

def f_posts(rng):
    """Posts and holes in a pattern, like wallpaper you have to roll through."""
    g = new(); m = rng.choice([3, 4, 5]); k = rng.choice([1, 2, 1]); vs = rng.choice([1, 2, 2, 3]); o = rng.randint(0, 4)
    hm = rng.choice([m, 2*m, m+1]); ho = rng.randint(1, hm-1); long = rng.random() < .4
    for c in range(1, W-1):
        for r in range(1, H-1):
            if r % vs == 0 and (c+(r//vs)*k+o) % m == 0:
                g[r][c] = '#'
                if long and c+1 < W-1: g[r][c+1] = '#'
            elif (c+r*k+ho) % hm == 0 and (r+o) % 2 == 0: g[r][c] = 'O'
    if rng.random() < .5:
        for r in range(H):
            for c in range(W//2): g[r][W-1-c] = g[r][c]
    if rng.random() < .6:                 # a wall or two to go round
        x = rng.randint(6, 13); y = rng.choice([1, 4]); rect(g, x, y, x, y+8, '#')
    if len(biggest_region(g)) < 70 or not ends(g, rng, .02): return None
    return g

def f_teeth(rng):
    """Teeth from above and below that never quite meet."""
    g = new(); ph, fr = rng.uniform(0, 6), rng.uniform(.5, 1.3); step = rng.choice([2, 3, 3]); th = 1 if step == 2 else rng.choice([1, 1, 2])
    for i, c in enumerate(range(2+rng.randint(0, 1), W-2, step)):
        n = round(7.5+2.4*math.sin(ph+i*fr))
        for t in range(th): rect(g, c+t, 1 if i % 2 else H-1-n, c+t, n if i % 2 else H-2, '#')
    if not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(6, 12)); return g

MOTIFS = ["#..|#..|###", "##.|.#.|.##", "###|.#.|.#.", "#.#|#.#|###", ".#.|###|.#.", "###|#..|#..", "#..|##.|.##",
          "####|#...|#.O.", "#..#|####|....", ".##.|#..#|#..#", "##..|..##", "###|#O.|#..", "#.|##|.#", "###|..#|.O#"]
def f_tiles(rng):
    """One little shape, stamped over and over, turned as it goes."""
    m = rng.choice(MOTIFS).split('|'); mw, mh = len(m[0]), len(m); g = new()
    dx, dy = mw+rng.choice([1, 1, 2]), mh+rng.choice([1, 1, 2]); turn = rng.choice(['h', 'v', 'both', 'none']); ox, oy = rng.randint(1, 3), rng.randint(1, 3)
    brick = rng.choice([0, 0, dx//2])
    for j, r in enumerate(range(oy, H-1, dy)):
        for i, c in enumerate(range(ox-(brick if j % 2 else 0), W-1, dx)):
            t = m
            if turn in ('h', 'both') and (i+j) % 2: t = [l[::-1] for l in t]
            if turn in ('v', 'both') and j % 2: t = t[::-1]
            for y, l in enumerate(t):
                for x, ch in enumerate(l):
                    if ch != '.': put(g, c+x, r+y, ch)
    for _ in range(rng.randint(2, 6)):    # join some of them up
        c, r = rng.choice(cells(' ', g))
        if sum(g[r+j][c+i] == '#' for i, j in D4) == 2: g[r][c] = '#'
    if len(biggest_region(g)) < 85 or not ends(g, rng): return None
    holes(g, rng, rng.randint(6, 13)); return g

def f_snake(rng):
    """There and back again, with something in the way in every lane."""
    vert = rng.random() < .35
    L, T = (12, 18) if vert else (18, 12); n = rng.choice([4, 5, 6]) if vert else rng.choice([3, 4, 5])
    w = split(rng, T, n, 1, 4)
    if not w: return None
    g = new(); at = (lambda a, b, ch: put(g, b, a, ch)) if vert else (lambda a, b, ch: put(g, a, b, ch))
    flip = rng.random() < .5; sp = spans(w)
    for i, (a, b) in enumerate(sp[:-1]):
        gap = rng.choice([1, 2, 2, 3]); lo = (i % 2 == 0) ^ flip
        for x in range(1, L+1):
            if not (x > L-gap if lo else x <= gap): at(x, b+1, '#')
    for i, (a, b) in enumerate(sp):
        if b-a >= 1:
            for x in range(4+rng.randint(0, 2), L-2, rng.choice([3, 4, 5])):
                y = a if (x//3) % 2 else b
                at(x, y, rng.choice('#O#'))
    if not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(6, 12)); return g


def f_bridges(rng):
    """Canyons full of holes, with a bridge or two over each."""
    g = new(); vert = rng.random() < .6; L, T = (18, 12) if vert else (12, 18)
    at = (lambda a, b, ch: put(g, a, b, ch)) if vert else (lambda a, b, ch: put(g, b, a, ch))
    x = rng.randint(3, 4); last = None
    while x < L-2:
        w = rng.randint(1, 3)
        gap = rng.randint(1, T-1)
        while last is not None and abs(gap-last) < T//3: gap = rng.randint(1, T-1)
        last = gap; two = rng.random() < .3; g2 = rng.randint(1, T-1); wide = rng.choice([1, 2, 2])
        for a in range(x, min(x+w, L-1)):
            for b in range(1, T+1):
                if not (gap <= b < gap+wide or (two and g2 <= b < g2+1)): at(a, b, 'O' if w > 1 or rng.random() < .85 else '#')
        x += w+rng.randint(2, 4)
    for _ in range(rng.randint(1, 5)):
        c, r = rng.choice(cells(' ', g))
        if all(g[r+j][c+i] in ' #' for i, j in D4): g[r][c] = '#'
    if not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(1, 5)); return g

def f_bubbles(rng):
    """Round chambers in solid rock, joined by passages."""
    g = new('#'); P = []
    for _ in range(200):
        x, y, q = rng.uniform(2.5, 16.5), rng.uniform(2.5, 10.5), rng.uniform(1.3, 2.6)
        if all(math.hypot(x-a, y-b) > q+c+.9 for a, b, c in P): P.append((x, y, q))
        if len(P) >= 8: break
    if len(P) < 5: return None
    for x, y, q in P:
        for c in range(1, W-1):
            for r in range(1, H-1):
                if math.hypot(c-x, r-y) <= q: g[r][c] = ' '
    todo, done = P[1:], [P[0]]
    links = []
    while todo:
        a, b = min(((a, b) for a in done for b in todo), key=lambda e: math.dist(e[0][:2], e[1][:2])*rng.uniform(.8, 1.2)); done.append(b); todo.remove(b); links.append((a, b))
    if rng.random() < .5: links.append(tuple(rng.sample(P, 2)))
    for a, b in links:
        x, y = round(a[0]), round(a[1]); u, v = round(b[0]), round(b[1]); hz = rng.random() < .5
        while (x, y) != (u, v):
            if (hz and x != u) or y == v: x += 1 if u > x else -1
            else: y += 1 if v > y else -1
            put(g, x, y, ' ')
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(6, 12)); return g

def f_isles(rng):
    """An archipelago: lumps of rock, some with a beach of holes."""
    g = new(); n = rng.randint(7, 12)
    for _ in range(n*8):
        w, h = rng.randint(2, 5), rng.randint(1, 3); c, r = rng.randint(1, 18-w+1), rng.randint(1, 12-h+1); m = 1
        if all(g[y][x] == ' ' or not inside(x, y) for x in range(c-m, c+w+m) for y in range(r-m, r+h+m)):
            for x in range(c, c+w):
                for y in range(r, r+h):
                    if (x in (c, c+w-1) and y in (r, r+h-1) and w > 2 and h > 1 and rng.random() < .55): continue
                    g[y][x] = '#'
            if rng.random() < .35: put(g, c-1 if rng.random() < .5 else c+w, r+h//2, 'O')
            n -= 1
            if not n: break
    for _ in range(rng.randint(2, 4)):     # sandbars join a few of them
        c, r = rng.choice(cells(' ', g))
        if sum(g[r+j][c+i] == '#' for i, j in D4) >= 2: g[r][c] = '#'
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(7, 14)); return g

def f_coil(rng):
    """A square spiral with lanes that swell and shrink."""
    g = new('#'); c0, r0, c1, r1 = 1, 1, 18, 12; path = []; side = 0
    first = True; k = 0
    while c1-c0 >= 1 and r1-r0 >= 1 and k < 9:
        w = rng.choice([1, 1, 2])
        if side == 0: rect(g, c0, r0, c1, min(r0+w-1, r1), ' '); path.append((c0, r0)); r0 += w+1; rect(g, max(c1-0, 1), r0-1, c1, r0-1, ' ')
        elif side == 1: rect(g, max(c1-w+1, c0), r0, c1, r1, ' '); c1 -= w+1; rect(g, c1+1, r1, c1+1, r1, ' ')
        elif side == 2: rect(g, c0, max(r1-w+1, r0), c1, r1, ' '); r1 -= w+1; rect(g, c0, r1+1, c0, r1+1, ' ')
        else: rect(g, c0, r0, min(c0+w-1, c1), r1, ' '); c0 += w+1; rect(g, c0-1, r0, c0-1, r0, ' ')
        side = (side+1) % 4; k += 1
    for _ in range(rng.randint(0, 2)):     # a short cut, guarded
        o = [(c, r) for c, r in cells('#', g) if inside(c, r) and ((g[r][c-1] == ' ' and g[r][c+1] == ' ') or (g[r-1][c] == ' ' and g[r+1][c] == ' '))]
        if o: c, r = rng.choice(o); g[r][c] = rng.choice('OO ')
    if rng.random() < .5: g = [row[::-1] for row in g]
    if rng.random() < .5: g = g[::-1]
    if not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(5, 10)); return g

def f_steps(rng):
    """Staircases down, across and down again."""
    g = new('#'); c, r, d = 1, 1, 1; w = rng.choice([1, 2, 2])
    rect(g, 1, 1, 2, 2, ' ')
    for _ in range(60):
        n = rng.randint(2, 4)
        for _ in range(n):
            if not 1 <= c+d <= W-2: d = -d; break
            c += d; rect(g, c, r, c, min(r+w-1, H-2), ' ')
        if rng.random() < .22: d = -d
        m = rng.randint(1, 2)
        for _ in range(m):
            if r+1 > H-2: break
            r += 1; rect(g, c, r, min(c+w-1, W-2), r, ' ')
        if r >= H-2: break
    if r < H-3: return None
    for _ in range(rng.randint(2, 4)):     # alcoves off the stairs
        x, y = rng.choice(cells(' ', g)); a, b = rng.choice(D4); rect(g, x+a, y+b, x+a*3 if a > 0 else x+a, y+b, ' ')
    if len(cells(' ', g)) < 60 or not ends(g, rng): return None
    if rng.random() < .5: g = [row[::-1] for row in g]
    holes(g, rng, rng.randint(5, 10)); return g

def f_bricks(rng):
    """A brick wall with bricks knocked out."""
    g = new(); bh = rng.choice([2, 2, 3]); bw = rng.choice([4, 5, 6]); o = rng.randint(0, 3)
    for j, r in enumerate(range(1+bh, H-1, bh+1)):
        for c in range(1, W-1): g[r][c] = '#'
    tops = [1]+list(range(2+bh, H-1, bh+1))
    for j, t in enumerate(tops):
        for c in range(o+(bw//2 if j % 2 else 0)+1, W-2, bw):
            if c > 1:
                rect(g, c, t, c, t+bh-1, '#')
                if rng.random() < .55: put(g, c, t+rng.randint(0, bh-1), ' ')
    for r in range(1+bh, H-1, bh+1):
        for _ in range(rng.randint(2, 4)):
            c = rng.randint(1, W-2); g[r][c] = ' '
            if rng.random() < .3: put(g, c+1, r, ' ')
    if len(biggest_region(g)) < 85: return None
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(7, 15)); return g

def f_wheel(rng):
    """Spokes round a hub."""
    g = new(); n = rng.choice([5, 6, 7, 8]); a0 = rng.uniform(0, 6.28); cx, cy = 9.5+rng.choice([-2, 0, 0, 2]), 6.5
    for k in range(n):
        a = a0+k*2*math.pi/n; lo, hi = (1.6, 7) if k % 2 else (3.2, 30)
        if rng.random() < .2: lo, hi = 2, 30
        q = lo
        while q < hi:
            c, r = round(cx+q*1.35*math.cos(a)), round(cy+q*math.sin(a))
            if not inside(c, r): break
            g[r][c] = '#'; q += .25
    m = (round(cx), round(cy))
    if g[m[1]][m[0]] != ' ': return None
    if rng.random() < .6:
        d, _ = flood(g, m); far = [x for x in d if g[x[1]][x[0]] == ' ']
        s = max(far, key=lambda x: d[x]+rng.uniform(0, 3)); g[m[1]][m[0]] = 'G'; g[s[1]][s[0]] = 'S'
    elif not ends(g, rng): return None
    holes(g, rng, rng.randint(9, 16)); return g

def f_kaleido(rng):
    """A quarter of a board, mirrored into all four corners."""
    a = rng.choice([f_cave, f_tiles, f_isles, f_mansion, f_bricks, f_town, f_slant])(rng)
    if not a: return None
    g = new(); c0, r0 = rng.randint(1, 9), rng.randint(1, 6); rot = rng.random() < .3
    for r in range(1, 7):
        for c in range(1, 10):
            ch = a[min(r0+r-1, H-2)][min(c0+c-1, W-2)]; ch = ' ' if ch in 'SGO' else ch
            for x, y in ((c, r), (W-1-c, H-1-r)): g[y][x] = ch
            for x, y in ((W-1-c, r), (c, H-1-r)):
                g[y][x] = ch if not rot else a[min(r0+(6-r), H-2)][min(c0+c-1, W-2)].replace('S', ' ').replace('G', ' ').replace('O', ' ')
    for x in range(1, W-1):
        if rng.random() < .3: g[6][x] = g[7][x] = ' '
    if len(biggest_region(g)) < 85 or not ends(g, rng): return None
    holes(g, rng, rng.randint(8, 16), 'r'); return g

def f_stars(rng):
    """A night sky: holes everywhere, evenly scattered, and a few planets."""
    g = new()
    for _ in range(rng.randint(2, 4)):
        x, y, q = rng.uniform(3, 16), rng.uniform(3, 10), rng.uniform(.8, 1.9)
        for c in range(1, W-1):
            for r in range(1, H-1):
                if math.hypot(c-x, r-y) <= q: g[r][c] = '#'
    if len(biggest_region(g)) < 120 or not ends(g, rng, .02): return None
    holes(g, rng, rng.randint(24, 40), None, rng.choice([2.0, 2.2, 2.3])); return g

def f_crossword(rng):
    """Black squares that read the same upside down."""
    g = new(); n = rng.randint(34, 52)
    for _ in range(400):
        if n <= 0: break
        c, r = rng.randint(1, W-2), rng.randint(1, H-2); l = rng.choice([1, 1, 2, 3]); v = rng.random() < .4
        t = [(c, r+i) if v else (c+i, r) for i in range(l)]
        t += [(W-1-x, H-1-y) for x, y in t]
        if not all(inside(*x) and g[x[1]][x[0]] == ' ' for x in t): continue
        for x, y in t: g[y][x] = '#'
        if len(biggest_region(g)) < len(cells(' ', g))-2:
            for x, y in t: g[y][x] = ' '
            continue
        n -= len(t)
    if not ends(g, rng): return None
    holes(g, rng, rng.randint(8, 14), 'r' if rng.random() < .6 else None); return g

def f_dashes(rng):
    """Broken lines at uneven spacing, like a circuit board."""
    g = new(); vert = rng.random() < .3
    L, T = (12, 18) if vert else (18, 12); at = (lambda a, b, ch: put(g, b, a, ch)) if vert else (lambda a, b, ch: put(g, a, b, ch))
    b = rng.randint(2, 3)
    while b <= T-1:
        a = rng.randint(1, 3)
        while a <= L:
            n = rng.randint(3, 7)
            for i in range(n):
                if a+i <= L: at(a+i, b, '#')
            if rng.random() < .5:
                for j in range(1, rng.randint(2, 3)): at(a+(n-1 if rng.random() < .5 else 0), b+j, '#')
            a += n+rng.choice([1, 1, 2])
        b += rng.choice([2, 2, 3])
    if len(biggest_region(g)) < 85 or not ends(g, rng): return None
    holes(g, rng, rng.randint(7, 14)); return g

SOLO = [f_bridges, f_bubbles, f_isles, f_coil, f_steps, f_bricks, f_wheel, f_kaleido, f_stars, f_crossword, f_dashes,
        f_mansion, f_hedge, f_river, f_lava, f_ribbon, f_rings, f_gates, f_cave, f_slant, f_town, f_posts, f_teeth, f_tiles, f_snake]
def f_border(rng):
    """Two worlds side by side and one door between them."""
    a, b = rng.sample(SOLO, 2); x, y = a(rng), b(rng)
    if not x or not y: return None
    cut = rng.randint(8, 11); g = new()
    for r in range(1, H-1):
        for c in range(1, W-1):
            ch = (x if c < cut else y)[r][c]; g[r][c] = ' ' if ch in 'SG' else ch
        g[r][cut] = '#'
    doors = [r for r in range(1, H-1) if g[r][cut-1] == ' ' and g[r][cut+1] == ' ']
    if not doors: return None
    g[rng.choice(doors)][cut] = ' '
    reg = biggest_region(g)
    L, R = [x for x in reg if x[0] < cut], [x for x in reg if x[0] > cut]
    if len(L) < 25 or len(R) < 25: return None
    door = next(((cut, r) for r in range(1, H-1) if g[r][cut] == ' '))
    d, _ = flood(g, door)
    s, t = max(L, key=lambda x: d[x]), max(R, key=lambda x: d[x])
    g[s[1]][s[0]] = 'S'; g[t[1]][t[0]] = 'G'
    holes(g, rng, rng.randint(2, 6)); return g


NAMES = {
'bridges': ("Rickety Wobbly Toll Troll Rope Broken Misty Last Swinging Covered Crooked Burning", "Bridge Crossing Canyon Gorge Ravine Span"),
'bubbles': ("Soap Fizzy Bath Lost Gum Pocket Hidden Echo Popcorn Secret Magma Pearl", "Bubbles Chambers Grotto Hollows Pods Pockets"),
'isles': ("Coral Pirate Treasure Sandy Lonely Parrot Coconut Monsoon Shark Driftwood Turtle Lost", "Isles Reef Lagoon Atoll Shoals Harbour"),
'coil': ("Dizzy Coiled Tight Rusty Clockwork Sleepy Wound-up Bouncy Velvet Endless Curly Liquorice", "Spring Coil Spiral Shell Fern Twister"),
'steps': ("Creaky Cellar Attic Moonlit Wonky Giant's Temple Icy Marble Back Tower Goblin", "Stairs Steps Ledges Descent Landing Terrace"),
'bricks': ("Loose Red Crumbling Old Prison Garden Chimney Mossy Bakery Dusty Harbour Wobbly", "Bricks Wall Kiln Mason Cellar Rubble"),
'wheel': ("Ferris Cart Wagon Cog Spinning Fortune Squeaky Mill Hamster Potter's Runaway Rusty", "Wheel Spokes Hub Carousel Axle Turbine"),
'kaleido': ("Frosty Lace Paper Glass Mirror Royal Velvet Crystal Woven Painted Silver Midnight", "Snowflake Doily Rug Window Quilt Mosaic"),
'stars': ("Shooting Distant Falling Quiet Winter Faraway Lost Twin Dusty Milky Southern Wandering", "Stars Galaxy Comet Cosmos Nebula Orbit"),
'crossword': ("Cryptic Sunday Seven-Down Inky Tricky Unsolved Coffee-Break Two-Way Backwards Quick Granny's Rainy", "Clue Crossword Puzzle Riddle Grid Anagram"),
'dashes': ("Short Fried Tangled Humming Copper Secret Blinking Overloaded Spare Solder Tiny Buzzing", "Circuit Wires Motherboard Relay Microchip Fuse"),
'mansion': ("Haunted Crooked Butler's Dusty Empty Whispering Abandoned Grand Creepy Uncle's Twelve-Door Upstairs", "Manor Hotel Hallways Library Ballroom Pantry"),
'hedge': ("Queen's Overgrown Foxglove Trimmed Thorny Topiary Rosebush Gardener's Green Summer Wild Bumblebee", "Hedge Maze Garden Orchard Labyrinth Thicket"),
'river': ("Winding Muddy Crocodile Roaring Beaver Otter Salmon Foggy Jungle Moonlight Silver Hippo", "River Rapids Bend Creek Delta Stream"),
'lava': ("Molten Smouldering Dragon's Boiling Ember Scorched Volcano Cinder Glowing Red-Hot Ashen Fiery", "Trail Ridge Path Pass Causeway Crust"),
'ribbon': ("Racing Birthday Gymnast's Kite Silk Looping Rollercoaster Tangled Red Flying Festival Runaway", "Ribbon Streamer Track Loop Lasso Shoelace"),
'rings': ("Onion Saturn's Tree Ripple Archery Donut Echo Smoke Hypno Circus Planet Bullseye", "Rings Orbits Circles Target Layers Halo"),
'gates': ("Rusty Castle Slalom Iron Picket Olympic Ticket Drawbridge Garden Starting Toll Guarded", "Gates Turnstile Hurdles Fence Barrier Shutters"),
'cave': ("Bear Dripping Pitch-Black Glowworm Smuggler's Hidden Mammoth Bat Frozen Echoing Miner's Sleepy", "Cave Cavern Tunnel Den Burrow Mine"),
'slant': ("Slippery Leaning Tilted Lopsided Sliding Italic Steep Skewed Landslide Drizzly Windy Toppled", "Slope Roof Rain Ramp Shingles Hillside"),
'town': ("Sleepy Rush-Hour Neon Midnight Taxi Market Detour Pothole Rainy Pigeon Tourist Downtown", "Town Streets Avenue Quarter Plaza Alley"),
'posts': ("Polka Bumper Birch Bamboo Checkered Picnic Pinstripe Toothpick Wallpaper Dotty Pepper Domino", "Forest Dots Pegs Pattern Grove Fence-Posts"),
'teeth': ("Crocodile Shark Dentist's Wobbly Vampire Zipper Icicle Bear Monster Sabre Hungry Grinning", "Teeth Jaws Bite Fangs Molars Smile"),
'tiles': ("Bathroom Kitchen Lego Cookie Jigsaw Origami Grandma's Slippery Broken Stamped Tumbling Biscuit", "Tiles Floor Pieces Mosaic Stamps Hooks"),
'snake': ("Sneaky Python's Garden Ticklish Lazy Slithering Desert Hissing Noodle Sidewinding Sleepy Cobra", "Snake Slither Wriggle Switchback Noodle Trail"),
'border': ("Two-Faced Split Odd Neighbour's Border Half-and-Half Mismatched Swapped Double Patchwork Tale-of-Two Either-Or", "Worlds Halves Neighbours Sides Twins Sandwich"),
}
SECOND = ["Again", "Returns", "Strikes Back"]

FAMILIES = {f.__name__[2:]: f for f in SOLO+[f_border]}

# --------------------------------------------------------------------- judging

def tidy(g):
    if not g: return None
    if (close_pockets(g) or 0) > 8: return None   # a big slab of filled-in floor buries the drawing
    p = route(g)
    if not p or not 20 <= len(p) <= 125: return None
    turns = sum((p[i][0]-p[i-1][0], p[i][1]-p[i-1][1]) != (p[i+1][0]-p[i][0], p[i+1][1]-p[i][1]) for i in range(1, len(p)-1))
    if (turns < 5 and len(cells('O', g)) < 24) or len(cells('O', g)) < 4: return None
    s = p[0]
    if any(g[s[1]+j][s[0]+i] == 'O' for i in (-1, 0, 1) for j in (-1, 0, 1)) and len(cells('O', g)) < 40: return None
    # A big empty floor is a dull one
    for r in range(1, H-5):
        for c in range(1, W-6):
            if all(g[r+j][c+i] in ' ' for i in range(6) for j in range(5)): return None
    return [''.join(r) for r in g]

# The last board of all: the cup. The short way down the left is a trap; go
# round the right and in up through the stem.
FINALE = ("The Golden Kubi", """
####################
#S                 #
# ################ #
# ### O      O ### #
# # #    G     # # #
# # #  O   O   # # #
# ####        #### #
#O  ###O    O###   #
#    ####  ####  O #
# O    ##  ##      #
#      ##  ##   O  #
# O  ####  ####  O #
#O                O#
####################""".strip().split("\n"))

def features(b):
    """Where the walls and holes are, blurred a little: what the eye compares."""
    out = []
    for ch in '#O':
        m = np.array([[x == ch for x in r[1:-1]] for r in b[1:-1]], float)
        q = np.pad(m, 1); n = np.pad(np.ones_like(m), 1)
        blur = lambda a: sum(a[1+j:13+j, 1+i:19+i] for i in (-1, 0, 1) for j in (-1, 0, 1))
        out.append((blur(q)/blur(n)).ravel())
    return np.concatenate(out)
def flips(b): return [b, [r[::-1] for r in b], b[::-1], [r[::-1] for r in b[::-1]]]
def distance(F, b):
    """How different every row of F is from board b, whichever way b is turned."""
    return np.min([np.abs(F-features(x)).mean(1)*2 for x in flips(b)], axis=0)

def drawn_boards():
    src = (FW/'src/MazeBoards.cpp').read_text(encoding='utf-8')
    return [(m[1], re.findall(r'"([#SGO ]{20})"', m[2])) for m in re.finditer(r'\{ "([^"]+)", \{(.*?)\} \}', src, re.S)]

SHARDS = max(2, min(12, (os.cpu_count() or 4)-4))
def robot(boards, work, first):
    """Every board through maze_check.cpp's pilots; {index: result}."""
    src = (FW/'src/MazeBoards.cpp').read_text(encoding='utf-8'); tail = src[src.index('const int MAZE_DRAWN_COUNT'):]
    inc = ['-I', work, '-I', SIM/'include', '-I', FW/'include', '-I', FW/'src']
    (work/'MazePack.h').write_text('#pragma once\n#include <stdint.h>\n#define MAZE_PACK_COUNT 0\n#define MAZE_PACK_BYTES 46\nstatic const uint8_t MAZE_PACK[1][46] = { { 0 } };\nstatic const char MAZE_PACK_NAMES[] = "";\n')
    objs = []
    for f in (SIM/'src/maze_check.cpp', FW/'src/MazeGame.cpp', SIM/'src/TFT_eSPI_Mock.cpp'):
        objs.append(work/(f.stem+'.o'))
        subprocess.run(['clang++', '-std=c++17', '-O2', *inc, '-c', f, '-o', objs[-1]], check=True, capture_output=True)
    def run(k):
        d = work/f'shard{k}'; d.mkdir(parents=True, exist_ok=True)
        rows = ''.join('{ "c%d", {%s} },\n' % (i, ','.join('"%s"' % r for r in boards[i])) for i in range(k, len(boards), SHARDS))
        (d/'boards.cpp').write_text('#include "MazeBoards.h"\n#include "MazePack.h"\n#include <string.h>\nconst MazeBoard MAZE_BOARDS[] = {\n{ "first", {%s} },\n%s};\n%s'
                                    % (','.join('"%s"' % r for r in first), rows, tail), encoding='utf-8')
        exe = d/'check.exe'
        subprocess.run(['clang++', '-std=c++17', '-O1', *inc, d/'boards.cpp', *objs, '-static', '-lws2_32', '-o', exe], check=True, capture_output=True)
        out = subprocess.run([exe], cwd=d, capture_output=True, text=True).stdout
        return {int(m[1]): dict(bfs=int(m[2]), holes=int(m[3]), dead=int(m[4]), tight=int(m[5]), out=m[6] == 'timeout', falls=int(m[7]), ok=m[8] == 'PASS')
                for m in re.finditer(r'c(\d+)\s+yes\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+) \|[^|]*\| *(timeout|[\d.]+s) falls (\d+)\s+(PASS|FAIL)', out)}
    done = {}
    with ThreadPoolExecutor(SHARDS) as ex:
        for r in ex.map(run, range(SHARDS)): done.update(r)
    return done

def themes():
    """MAZE_THEMES + gold from MazeThemes.h as {name: [rgb, ...]}, in order."""
    src = (FW/'src/MazeThemes.h').read_text(encoding='utf-8'); out = {}
    def rgb(t):
        m = re.match(r'RGB16\((\d+), (\d+), (\d+)\)', t)
        if m: r, g, b = map(int, m.groups()); return (r & 0xF8, g & 0xFC, b & 0xF8)
        v = int(t, 16); return ((v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3)
    for m in re.finditer(r'\{ "([^"]+)",\s*((?:(?:RGB16\([^)]*\)|0x\w+),?\s*){10})\}', src):
        out[m[1]] = [rgb(x) for x in re.findall(r'RGB16\([^)]*\)|0x\w+', m[2])]
    return out
def contrast(a, b):
    def lum(c): return sum(k*((x/255/12.92) if x/255 <= .04045 else ((x/255+.055)/1.055)**2.4) for k, x in zip((.2126, .7152, .0722), c))
    x, y = sorted((lum(a), lum(b)), reverse=True); return (x+.05)/(y+.05)
def check_themes():
    ok = True
    for n, (floor, wall, light, shadow, rim, ga, gb, ball, shade, acc) in themes().items():
        v = {'ball/floor': (contrast(ball, floor), 6), 'rim/hole': (contrast(rim, (0, 0, 0)), 3), 'rim/floor': (contrast(rim, floor), 2.8), 'wall/floor': (contrast(wall, floor), 1.7),
             'bevel/floor': (contrast(light, floor), 4), 'goal/floor': (contrast(ga, floor), 4), 'clock': (contrast(acc, (0, 0, 0)), 6), 'ball/wall': (contrast(ball, wall), 1.3)}
        bad = [f'{k} {x:.1f} < {m}' for k, (x, m) in v.items() if x < m]; ok &= not bad
        print(f"{n:12s}", ' '.join(f'{k} {x:.1f}' for k, (x, _) in v.items()), 'LOW: '+', '.join(bad) if bad else 'ok')
    return ok

def sheet(items, path, cols=6, s=12):
    """items: (label, board, board number) - painted in that number's theme."""
    from PIL import Image, ImageDraw
    T = list(themes().values()); bw, bh = W*s+10, H*s+24; rows = (len(items)+cols-1)//cols
    im = Image.new('RGB', (cols*bw, rows*bh), (0, 0, 0)); d = ImageDraw.Draw(im)
    for n, (label, b, num) in enumerate(items):
        floor, wall, light, shadow, rim, ga, gb, ball, shade, _ = T[-1] if num == 1000 else T[((num-1)//100) % (len(T)-1)]
        x0, y0 = (n % cols)*bw+5, (n//cols)*bh+18
        d.text((x0, y0-14), label, fill=(210, 210, 210))
        for r in range(H):
            for c in range(W):
                x, y, ch = x0+c*s, y0+r*s, b[r][c]; e = s-1
                if ch == '#':
                    d.rectangle([x, y, x+e, y+e], fill=wall); d.line([x, y+e, x, y, x+e, y], fill=light); d.line([x, y+e, x+e, y+e, x+e, y], fill=shadow)
                else: d.rectangle([x, y, x+e, y+e], fill=floor)
                if ch == 'O': d.ellipse([x+1, y+1, x+e-1, y+e-1], fill=(0, 0, 0), outline=rim)
                if ch == 'G':
                    for i in range(4):
                        for j in range(4): d.rectangle([x+i*s//4, y+j*s//4, x+(i+1)*s//4-1, y+(j+1)*s//4-1], fill=gb if (i+j) & 1 else ga)
                if ch == 'S': d.ellipse([x+2, y+2, x+e-2, y+e-2], fill=ball)
    im.save(path)

def pack(b):
    n = [' #O'.index(ch if ch in '#O' else ' ') for r in b[1:-1] for ch in r[1:-1]]+[0]*4
    by = [sum(n[i+k]*3**k for k in range(5)) for i in range(0, 216, 5)]
    flat = ''.join(r[1:-1] for r in b[1:-1])
    return by+[flat.index('S'), flat.index('G')]

def write_pack(final):
    h = '#pragma once\n// Generated by tools/maze_forge.py. Do not edit by hand.\n#include <stdint.h>\n#define MAZE_PACK_COUNT %d\n#define MAZE_PACK_BYTES 46\nextern const uint8_t MAZE_PACK[][MAZE_PACK_BYTES];\nextern const char MAZE_PACK_NAMES[];\n' % len(final)
    c = '// Generated by tools/maze_forge.py. Do not edit by hand.\n// The format is described at MazeBoardView in MazeBoards.cpp.\n#include "MazePack.h"\n\nconst uint8_t MAZE_PACK[][MAZE_PACK_BYTES] = {\n'
    c += ''.join('    {%s},\n' % ','.join(map(str, pack(b))) for _, b in final)+'};\n\nconst char MAZE_PACK_NAMES[] =\n'
    c += '\n'.join('    "%s\\0"' % n for n, _ in final)+';\n'
    (FW/'src/MazePack.h').write_text(h, encoding='utf-8', newline='\n'); (FW/'src/MazePack.cpp').write_text(c, encoding='utf-8', newline='\n')

def make(job):
    seed, kind, name, want = job; out = []
    fn = (lambda r: picture(r, name)) if kind == 'picture' else (lambda r: word(r, name)) if kind == 'word' else FAMILIES[kind]
    for i in range(want*25):
        if len(out) >= want: break
        b = tidy(fn(random.Random(f'{seed}/{kind}/{name}/{i}')))
        if b: out.append(dict(id=f'{name or kind}-{i}', kind=kind, name=name, b=b))
    return out

CHAPTER = 50
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--total', type=int, default=1000, help='boards altogether, the drawn ones included')
    ap.add_argument('--seed', type=int, default=2026); ap.add_argument('--per', type=int, default=110, help='candidates per family')
    ap.add_argument('--out', default=str(Path(tempfile.gettempdir())/'kubi_maze_forge')); ap.add_argument('--write', action='store_true')
    ap.add_argument('--reuse', action='store_true', help='pick again from the last run, without the robot')
    ap.add_argument('--reject', default='', help='file with ids to leave out, one per line'); ap.add_argument('--themes', action='store_true')
    a = ap.parse_args()
    if a.themes: raise SystemExit(0 if check_themes() else 1)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    old = drawn_boards(); want = a.total-len(old)-1
    jobs = [(a.seed, 'picture', n, 12) for n in PICTURES]+[(a.seed, 'word', n, 10) for n in WORDS]+[(a.seed, n, '', a.per) for n in FAMILIES]
    if a.reuse: cand, res = pickle.loads((out/'played.pkl').read_bytes())
    else:
        with ProcessPoolExecutor(SHARDS) as ex: cand = [c for l in ex.map(make, jobs) for c in l]
        res = robot([c['b'] for c in cand]+[FINALE[1]], out, old[0][1])
        (out/'played.pkl').write_bytes(pickle.dumps((cand, res)))
    print(len(cand), 'candidates', dict(Counter(c['kind'] for c in cand)), flush=True)
    if not res.get(len(cand), {}).get('ok'): raise SystemExit('the finale cannot be cleared')
    bad = set(Path(a.reject).read_text().split('\n')) if a.reject else set()
    pool = [{**c, **res[i]} for i, c in enumerate(cand) if i in res and res[i]['ok'] and res[i]['tight'] <= 3 and c['id'] not in bad]
    print(len(pool), 'cleared by the robot', flush=True)
    F = np.array([features(c['b']) for c in pool]); near = np.min([distance(F, b) for _, b in old], axis=0)
    q = np.array([.6-abs(c['bfs']-55)/90 + min(c['holes'], 14)/25 - .03*max(0, c['dead']-9) + min(c['falls'], 25)/70 - (.3 if c['falls'] > 75 else 0) for c in pool])
    perpic, perword = 4, 3
    named = min(want, len(PICTURES)*perpic)+len(WORDS)*perword
    cap = math.ceil(max(0, want-named)/len(FAMILIES))+1
    used, per, chosen, gaps = Counter(), Counter(), [], []; alive = np.ones(len(pool), bool)
    while len(chosen) < want:
        sc = q+4*np.minimum(near, .5)
        sc = sc + np.array([(.5 if c['name'] else 0)-(1.2*per[c['name']] if c['name'] else 1.2*used[c['kind']]/cap) for c in pool]); sc[~alive | (near < .10)] = -99
        k = int(np.argmax(sc))
        if sc[k] < -50: break
        c = pool[k]; alive[k] = False
        if per[c['name']] >= (perpic if c['kind'] == 'picture' else perword) if c['name'] else used[c['kind']] >= cap: continue
        chosen.append(c); used[c['kind']] += 1; gaps.append(near[k])
        if c['name']: per[c['name']] += 1
        near = np.minimum(near, distance(F, c['b']))
    print(len(chosen), 'chosen, look-alike gap min %.2f median %.2f' % (min(gaps), np.median(gaps)), dict(used), flush=True)
    # Chapters: each kind spread evenly over all of them, easiest first
    rng = random.Random(a.seed); hard = lambda c: c['falls']+(60 if c['out'] else 0)+c['holes']*.5+c['bfs']*.15
    for k in used:
        l = sorted((c for c in chosen if c['kind'] == k), key=hard)
        for i, c in enumerate(l): c['at'] = (i+rng.random())/len(l)
    # A picture's repeats must not follow each other
    for n in sorted({c['name'] for c in chosen if c['name']}):   # sorted: a set's order changes every run
        l = sorted((c for c in chosen if c['name'] == n), key=lambda c: c['at']); o = rng.random()
        for i, c in enumerate(l): c['at'] = (i+o)/len(l)
    chosen.sort(key=lambda c: c['at']); line = []
    first = CHAPTER-len(old) % CHAPTER if len(old) % CHAPTER else CHAPTER
    ch = [chosen[:first]]+[chosen[i:i+CHAPTER] for i in range(first, len(chosen), CHAPTER)]
    for part in ch:
        pics = [c for c in part if c['kind'] == 'picture']; end = max(pics, key=hard) if pics else None
        rest = [c for c in part if c is not end]; rng.shuffle(rest)
        while rest:
            left = Counter(c['kind'] for c in rest)
            opts = [c for c in rest if not line or c['kind'] not in [x['kind'] for x in line[-3:]]] or rest
            pick = max(opts, key=lambda c: (left[c['kind']], -hard(c))); line.append(pick); rest.remove(pick)
        if end: line.append(end)
    # Names: a picture's second time round is a sequel, the rest from the lists
    seen, taken = Counter(), {n for n, _ in old}|{FINALE[0]}|set(PICTURES)|set(WORDS); bags = {}
    for k, (x, y) in NAMES.items():
        x, y = x.split(), y.split(); rng.shuffle(x); rng.shuffle(y)
        bags[k] = [f'{x[(i+j) % len(x)]} {y[i % len(y)]}'.replace('-', ' ') for j in range(len(x)) for i in range(len(y))]
    for c in line:
        if c['name']:
            seen[c['name']] += 1; c['title'] = c['name']+['', ' II', ' III', ' IV', ' V'][seen[c['name']]-1]
        else:
            c['title'] = next(n for n in bags[c['kind']] if n not in taken and len(n) <= 21 and len(set(n.lower().split())) == len(n.split())); taken.add(c['title'])
    final = [(c['title'], c['b']) for c in line]+[FINALE]
    assert len({n for n, _ in final}) == len(final) and len({''.join(b) for _, b in final+old}) == len(final)+len(old)
    with open(out/'boards.txt', 'w', encoding='utf-8') as f:
        for i, c in enumerate(line): f.write(f"{len(old)+1+i} {c['title']} | {c['id']} | route {c['bfs']} holes {c['holes']} falls {c['falls']}{' timeout' if c['out'] else ''}\n"+'\n'.join(c['b'])+'\n')
    items = [(f"{len(old)+1+i} {n}"+(f" [{line[i]['id']}]" if i < len(line) and not line[i]['name'] else ''), b, len(old)+1+i) for i, (n, b) in enumerate(final)]
    for old_sheet in out.glob('sheet_*.png'): old_sheet.unlink()
    for i in range(0, len(items), CHAPTER): sheet(items[i:i+CHAPTER], out/f'sheet_{i//CHAPTER+1:02d}.png')
    if a.write: write_pack(final); print('wrote MazePack.cpp with', len(final), 'boards')

if __name__ == '__main__': main()
