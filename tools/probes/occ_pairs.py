#!/usr/bin/env python3
"""occ_pairs.py — перекрытие юнитов по OCC-трассе (LDHOOK_MOB_OCC=1).

Отвечает на вопрос «мобы стоят друг в друге?» числами, а не глазами:
  OVERLAY — пары выборок двух юнитов в окне --window тиков, чьи позиции
            совпадают точно (float-биты равны) или ближе --eps;
  SHARED  — цели (unit+0xa4..0xac), на которые нацелено более одного юнита;
  MELEE   — доля выборок, где расстояние до цели <= --melee (юнит в бою, не застрял).

Позиция и цель — float-биты в полях px/pz и t0/t2 строки OCC (battle/occ.cpp).
Пары считаются по соседним строкам (выборки юнитов идут вперемешку), поэтому
окно --window в тиках, а не «в одном тике».

Запуск:
  python3 tools/probes/occ_pairs.py "<hdlog>" [--window 20] [--eps 0.05] [--melee 3.0]
"""
import argparse
import math
import re
import struct
import sys

OCC_RE = re.compile(
    r"OCC tick=(\d+) unit=(-?\d+) cx=(-?\d+) cy=(-?\d+) cz=(-?\d+) "
    r"px=(-?\d+) py=(-?\d+) pz=(-?\d+) t0=([0-9a-fA-F]{1,8}) "
    r"t1=([0-9a-fA-F]{1,8}) t2=([0-9a-fA-F]{1,8}) s1=(-?\d+) s2=(-?\d+) "
    r"code=(-?\d+)")


def f32(bits):
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def sane(v):
    return abs(v) < 1e4


def load(path):
    """-> список (tick, unit, x, z, tx, tz), только строки с валидными float."""
    out = []
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            m = OCC_RE.search(line)
            if not m:
                continue
            x, z = f32(int(m.group(6))), f32(int(m.group(8)))
            tx, tz = f32(int(m.group(9), 16)), f32(int(m.group(11), 16))
            out.append((int(m.group(1)), int(m.group(2)), x, z, tx, tz))
    return out


def report(recs, window, eps, melee):
    overlay = exact = 0
    min_pairs = []
    n = len(recs)
    for i in range(n):
        t, u, x, z, _, _ = recs[i]
        for j in range(i + 1, min(i + 12, n)):
            t2, u2, x2, z2, _, _ = recs[j]
            if u == u2 or t2 - t > window:
                continue
            d = math.hypot(x - x2, z - z2)
            if d <= eps:
                overlay += 1
                if x == x2 and z == z2:
                    exact += 1
                min_pairs.append((round(d, 3), u, u2))

    shared = {}
    melee_hits = 0
    with_target = 0
    for _, u, x, z, tx, tz in recs:
        if not (sane(tx) and sane(tz)) or (tx == 0.0 and tz == 0.0):
            continue
        with_target += 1
        key = (round(tx * 5), round(tz * 5))
        shared.setdefault(key, set()).add(u)
        if math.hypot(tx - x, tz - z) <= melee:
            melee_hits += 1

    multi = {k: v for k, v in shared.items() if len(v) > 1}
    print("OCC samples=%d units=%d overlay_pairs=%d (exact=%d) eps=%g window=%d"
          % (len(recs), len(set(r[1] for r in recs)), overlay, exact, eps, window))
    print("shared_targets=%d max_units_per_target=%d"
          % (len(multi), max([len(v) for v in multi.values()] or [0])))
    if with_target:
        print("melee_share=%.2f (%d/%d samples within %.1f of target)"
              % (melee_hits / float(with_target), melee_hits, with_target, melee))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--window", type=int, default=20)
    ap.add_argument("--eps", type=float, default=0.05)
    ap.add_argument("--melee", type=float, default=3.0)
    a = ap.parse_args()
    recs = load(a.log)
    if not recs:
        print("нет OCC-строк (LDHOOK_MOB_OCC не включён?)")
        return 2
    report(recs, a.window, a.eps, a.melee)
    return 0


if __name__ == "__main__":
    sys.exit(main())
