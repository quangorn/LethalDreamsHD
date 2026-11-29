#!/usr/bin/env python3
"""Генератор HTML-страниц: заклинания и существа Lethal Dreams.

Читает (только чтение):
  decompiled_fixed/spells/spells.py      — регистрации AddRegisteredSpell/AddMagic
  decompiled_fixed/spells/spell_constants.py — SF* флаги
  decompiled_fixed/mentality/balltecharacters_constants.py — CF* флаги существ
  decompiled_fixed/mentality/units_base.py — регистрации UnitInformation
  decompiled_fixed/dictionary_rus.py     — русские тексты (cp1251 в hex-эскейпах)
  decompiled_fixed/overland_map.py       — BMiniDomain: тексты тайлов-доменов
  config[game.root]/data/textures/*.btf  — иконки, раскод через tools/btf/unpack_btf

Выход: самодостаточные HTML (UTF-8, иконки base64, фиксированная навигация+поиск+фильтр школ).
Игра не трогается.

Запуск: python3 tools/spells/gen_spells_html.py --out spells.html --units-out units.html
"""
import argparse
import ast
import base64
import binascii
import html
import os
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "btf"))
import paths
import unpack_btf as btf

DICT = {}

# ---------- тексты ----------

def rus(s):
    """cp1251 hex-escape -> str: \\xNN in latin1 codepoints -> cp1251."""
    return s.encode("latin-1").decode("cp1251")

def load_dict(path):
    vals = {}
    for line in open(path, "r", encoding="utf-8"):
        m = re.match(r"^(\w+) = (.*)$", line.rstrip("\n"))
        if not m:
            continue
        key, raw = m.group(1), m.group(2)
        try:
            v = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            continue
        if isinstance(v, str):
            vals[key] = rus(v).strip()
    return vals

def tt_text(s):
    parts = []
    for seg in s.split("||"):
        seg = re.sub(r"^\^[A-Z]", "", seg).strip()
        if seg:
            parts.append(seg)
    return parts

# ---------- константы флагов ----------

SF = {}
for line in open(ROOT / "decompiled_fixed" / "spells" / "spell_constants.py", "r", encoding="utf-8"):
    m = re.match(r"^(SF\w+) = (\d+)$", line.strip())
    if m:
        SF[m.group(1)] = int(m.group(2))

CF = {}
for line in open(ROOT / "decompiled_fixed" / "mentality" / "balltecharacters_constants.py", "r", encoding="utf-8"):
    m = re.match(r"^(CF_\w+) = (\d+)$", line.strip())
    if m:
        CF[m.group(1)] = int(m.group(2))

CF_LABELS = [(CF["CF_DEFEND"], "Защитник"), (CF["CF_ATTACK"], "Атакующий"),
             (CF["CF_ASSAULT"], "Штурмовик"), (CF["CF_ROUMING"], "Блуждающий"),
             (CF["CF_SPECIAL"], "Особый"), (CF["CF_FLYING"], "Летающий"),
             (CF["CF_SPELLCASTER"], "Маг"), (CF["CF_MESSENGER"], "Вестник")]

def split_args(s):
    args, depth, quote, cur = [], 0, False, []
    i = 0
    while i < len(s):
        c = s[i]
        if quote:
            cur.append(c)
            if c == "\\" and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 2
                continue
            if c == "'":
                quote = False
            i += 1
            continue
        if c == "'":
            quote = True
            cur.append(c)
        elif c in "([{":
            depth += 1
            cur.append(c)
        elif c in "]})":
            depth -= 1
            cur.append(c)
        elif c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if cur:
        args.append("".join(cur).strip())
    return args

def text_arg(a):
    a = a.strip()
    if a == "None":
        return ""
    m = re.match(r"^dict\.(\w+)$", a)
    if m:
        return DICT.get(m.group(1), "")
    if a.startswith("'"):
        return ast.literal_eval(a)
    return ""

def flag_eval(a, consts):
    a = a.strip()
    if not a:
        return 0
    try:
        return int(eval(a, {"__builtins__": {}}, dict(consts)))
    except Exception:
        return 0

def parse_registrations():
    spells = []
    schools = {}
    tiles = {}
    for line in open(ROOT / "decompiled_fixed" / "overland_map.py", "r", encoding="utf-8"):
        line = line.strip()
        if "BMiniDomain(" in line:
            seg = line[line.index("BMiniDomain(") + len("BMiniDomain("):]
            a = split_args(seg.rstrip(")"))
            if len(a) < 12 or not a[1].startswith("dict.Domain"):
                continue
            ab = a[11]
            if ab.startswith("'"):
                tiles[ast.literal_eval(ab)] = {
                    "name": text_arg(a[1]), "desc": text_arg(a[2]),
                    "longdesc": text_arg(a[3]), "bigpic": ast.literal_eval(a[8]),
                }
    for line in open(ROOT / "decompiled_fixed" / "spells" / "spells.py", "r", encoding="utf-8"):
        line = line.strip()
        if line.startswith("AddMagic("):
            a = split_args(line[len("AddMagic("):].rstrip(")"))
            schools[ast.literal_eval(a[0])] = {
                "name": text_arg(a[1]),
                "desc": text_arg(a[2]),
                "color": ast.literal_eval(a[3]),
            }
        elif re.match(r"^(s = )?AddRegisteredSpell\(", line):
            seg = line[line.index("AddRegisteredSpell(") + len("AddRegisteredSpell("):]
            a = split_args(seg.rstrip(")"))
            spells.append({
                "key": ast.literal_eval(a[0]),
                "name": text_arg(a[1]),
                "level": int(a[2]),
                "icon": ast.literal_eval(a[6]) if a[6] not in ("None", "") else "",
                "type": int(a[7]),
                "magic": ast.literal_eval(a[8]) if a[8] != "None" else "",
                "desc": text_arg(a[9]),
                "flags": flag_eval(a[11], SF),
                "next": ast.literal_eval(a[12]),
                "bigpic": ast.literal_eval(a[13]),
                "longdesc": text_arg(a[14]),
                "units": [text_arg(x) for x in split_args(a[15].strip()[1:-1])],
                "tt": text_arg(a[16]),
            })
    return spells, schools, tiles

def parse_units():
    units = []
    for line in open(ROOT / "decompiled_fixed" / "mentality" / "units_base.py", "r", encoding="utf-8"):
        line = line.strip()
        if "UnitInformation(" in line:
            seg = line[line.index("UnitInformation(") + len("UnitInformation("):]
            a = split_args(seg.rstrip(")"))
            units.append({
                "key": ast.literal_eval(a[0]),
                "flags": flag_eval(a[2], CF),
                "bigpic": ast.literal_eval(a[4]),
                "name": text_arg(a[5]),
                "longdesc": text_arg(a[6]),
                "icon": ast.literal_eval(a[7]) if a[7] not in ("None", "") else "",
                "magic": ast.literal_eval(a[8]) if a[8] != "None" else "",
            })
    return units

# ---------- иконки ----------

def png_bytes(w, h, rows):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", binascii.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

def scale_rows(rows, w, h, k):
    nw, nh = w // k, h // k
    out = []
    for y in range(nh):
        line = bytearray(nw * 4)
        for x in range(nw):
            r = g = b = a = n = 0
            for yy in range(y * k, y * k + k):
                src = rows[yy]
                for xx in range(x * k, x * k + k):
                    o = xx * 4
                    r += src[o]; g += src[o + 1]; b += src[o + 2]; a += src[o + 3]
                    n += 1
            line[x * 4] = r // n; line[x * 4 + 1] = g // n
            line[x * 4 + 2] = b // n; line[x * 4 + 3] = a // n
        out.append(bytes(line))
    return out, nw, nh

ICON_CACHE = {}

def icon_b64(name, target_w):
    if not name:
        return None
    if name in ICON_CACHE:
        return ICON_CACHE[name]
    path = paths.game_path("data", "textures", name.replace(".tga", ".btf"))
    res = None
    try:
        d = btf.parse_btf(open(path, "rb").read())
        w, h, bpp, P = d["dims"][0]
        if bpp == 4:
            rows = btf.decode32(d["blob"], w, h, "RGBA", False)
        elif bpp == 3:
            rows = btf.decode24(d["blob"], w, h, "RGB", False)
        else:
            rows = btf.decode_indexed(d["blob"], w, h, 0, False)
        rows = rows[::-1]  # арты в установке лежат bottom-up (проверено визуально)
        k = max(1, w // target_w)
        rows, w, h = scale_rows(rows, w, h, k)
        res = base64.b64encode(png_bytes(w, h, rows)).decode("ascii")
    except Exception:
        res = None
    ICON_CACHE[name] = res
    return res

# ---------- HTML: общий каркас ----------

SCHOOL_ORDER = ["Evocation", "Incarnation", "Necromancy", "Portal",
               "Transmutation", "Enchantment", "Images", "Chaos", ""]

def slug(s):
    return re.sub(r"[^A-Za-z0-9]", "_", s) or "none"

def school_col(m, schools):
    return "rgb(%d,%d,%d)" % tuple(schools[m]["color"]) if m in schools else "#888"

CSS = """
body{margin:0;background:#16121c;color:#e8e2d0;font-family:Georgia,serif}
#nav{position:fixed;top:0;left:0;right:0;background:#241b2f;border-bottom:2px solid #6b5a8a;padding:8px 14px;z-index:10}
#nav .row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:2px 0}
#nav a{color:#e8e2d0;text-decoration:none;padding:3px 8px;border:1px solid #6b5a8a;border-radius:4px;background:#2c2139;font-size:14px;white-space:nowrap;cursor:pointer}
#nav a:hover{background:#3c2f4d}
#nav a.cat{font-weight:bold;border-color:#b08d4a;color:#ffd68a}
#nav a.act{outline:2px solid #ffd68a;font-weight:bold}
#search{width:280px;padding:3px 6px;font-size:14px;border-radius:4px;border:1px solid #6b5a8a;background:#2c2139;color:#e8e2d0}
main{max-width:1100px;margin:0 auto;padding:16px}
h2.school{margin:22px 0 10px;padding:6px 10px;border-radius:5px;color:#16121c;font-size:22px}
h2.school .cnt{font-weight:normal;font-size:14px;opacity:.7}
.cat-h{margin:30px 0 6px;font-size:26px;color:#ffd68a;border-bottom:1px solid #6b5a8a}
.subnav{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.subnav a{color:#e8e2d0;text-decoration:none;font-size:13px;padding:2px 7px;border:1px solid #6b5a8a;border-radius:4;background:#2c2139}
.card{display:flex;gap:14px;background:#201a28;border:1px solid #3d3152;border-radius:6;padding:12px;margin:10px 0}
.card img{max-width:150px;max-height:150px;align-self:flex-start;background:#120d16;border-radius:4}
.card .body{flex:1;min-width:0}
.card .top{display:flex;align-items:baseline;gap:10px;margin-bottom:6px}
.lvl{color:#ffd68a;font-weight:bold;font-size:18px;white-space:nowrap}
.nm{font-size:20px;color:#fff}
.desc{white-space:pre-wrap;font-size:15px;line-height:1.45}
details{margin-top:8px}
summary{cursor:pointer;color:#b08d4a}
.long{white-space:pre-wrap;font-size:14px;line-height:1.5;color:#cfc6b2;margin-top:6px}
.chain{font-size:13px;color:#8fa8d0;margin-top:8px}
.chain b{color:#a9c2e4}
.units{font-size:13px;color:#8fbf8f;margin-top:4px}
.props{font-size:13px;color:#c9a36a;margin-top:4px}
#count{color:#8a8070;font-size:13px}
.hidden{display:none}
[id]{scroll-margin-top:140px}
"""

JS = """
var school='';
function fitnav(){
  var h=document.getElementById('nav').offsetHeight;
  document.getElementById('mainbox').style.marginTop=h+'px';
}
window.addEventListener('load',fitnav);
window.addEventListener('resize',fitnav);
function setschool(s){
  school=s;
  document.querySelectorAll('#nav .chip').forEach(function(el){
    el.classList.toggle('act', el.getAttribute('data-s')==s);
  });
  flt();
}
function flt(){
  var q=document.getElementById('search').value.toLowerCase();
  var n=0;
  document.querySelectorAll('.card').forEach(function(c){
    var ok=(!q || c.innerText.toLowerCase().indexOf(q)>=0) && (!school || c.getAttribute('data-school')==school);
    c.classList.toggle('hidden', !ok);
    if(ok) n++;
  });
  document.querySelectorAll('.sec').forEach(function(s){
    s.classList.toggle('hidden', s.querySelectorAll('.card:not(.hidden)').length==0);
  });
  document.getElementById('count').textContent = (q||school)? n+' совпадений' : '';
}
"""

def head(title, schools, cats_keys):
    """Общий header: css + фиксированная панель (категории, школы, поиск)."""
    out = []
    out.append("<!DOCTYPE html>\n<html lang='ru'>\n<head>\n<meta charset='utf-8'>")
    out.append("<title>%s</title>\n<style>%s</style>\n</head>\n<body>\n<div id='nav'>" % (title, CSS))
    nav = ["<div class='row'>"]
    for cid, cname in cats_keys:
        nav.append("<a class='cat' href='#cat_%s'>%s</a>" % (cid, cname))
    nav.append("<input id='search' placeholder='поиск: имя или текст' oninput='flt()'>")
    nav.append("<span id='count'></span></div><div class='row'>")
    nav.append("<a class='chip act' data-s='' onclick='setschool(\"\")'>все школы</a>")
    for m in SCHOOL_ORDER:
        if m and m in schools:
            col = school_col(m, schools)
            nav.append("<a class='chip' data-s='%s' style='border-color:%s;color:%s' "
                       "onclick=\"setschool('%s')\">%s</a>" % (m, col, col, m, schools[m]["name"]))
    nav.append("</div></div>\n<main id='mainbox'>")
    out.append("".join(nav))
    return out

def subnav(cats, c):
    subs = []
    for m in SCHOOL_ORDER:
        if cats.get(c, {}).get(m):
            label = schools_global[m]["name"] if m in schools_global else ("События" if c == "event" else "Без школы")
            subs.append("<a href='#%s_%s' style='border-color:%s;color:%s'>%s</a>"
                        % (c, slug(m), school_col(m, schools_global), school_col(m, schools_global), label))
    return "<div class='subnav'>%s</div>" % "".join(subs)

schools_global = {}

def card_html(school, name, lvl, b64, desc, longdesc, tt, chain, units, props, summoned=None):
    out = ["<div class='card' data-school='%s'>" % school]
    if b64:
        out.append("<img src='data:image/png;base64,%s' alt=''>" % b64)
    out.append("<div class='body'>")
    out.append("<div class='top'><span class='lvl'>%s</span><span class='nm'>%s</span></div>" % (lvl, html.escape(name)))
    if desc:
        out.append("<div class='desc'>%s</div>" % html.escape(desc))
    if longdesc:
        out.append("<div class='long' style='margin-top:0'>%s</div>" % html.escape(longdesc))
    if tt:
        out.append("<details><summary>Тултип как в игре</summary><div class='long'>%s</div></details>"
                   % "<br>".join(html.escape(t) for t in tt))
    if chain:
        out.append("<div class='chain'><b>Открывает исследования:</b> %s</div>"
                   % ", ".join(html.escape(x) for x in chain))
    if units:
        out.append("<div class='units'><b>Создаваемые существа:</b> %s</div>"
                   % ", ".join(html.escape(u) for u in units))
    if summoned:
        out.append("<div class='chain'><b>Призывается:</b> %s</div>" % html.escape(summoned))
    if props:
        out.append("<div class='props'>%s</div>" % html.escape(props))
    out.append("</div></div>")
    return "".join(out)

# ---------- страницы ----------

def build_spells_html(spells, schools, tiles):
    global schools_global
    schools_global = schools
    key_name = {sp["key"]: sp["name"] for sp in spells}
    cats = {}
    for sp in spells:
        tile = tiles.get(sp["key"])
        cat = category(sp)
        desc = sp["desc"] or (tile and tile["desc"]) or ""
        if not desc:
            continue
        longdesc = sp["longdesc"] or (tile and tile["longdesc"]) or ""
        if "bazoooo" in desc.lower() or "bazoooo" in longdesc.lower():
            continue  # placeholder-текст
        if not sp["magic"] and cat != "event":
            continue
        cats.setdefault(cat, {}).setdefault(sp["magic"], []).append(sp)
    CATS = [("battle", "Боевые заклинания"), ("overland", "Глобальные заклинания"),
            ("domain", "Способности доменов"), ("event", "Глобальные события")]
    out = head("Заклинания Lethal Dreams", schools, CATS)
    for c, cname in CATS:
        out.append("<h2 class='cat-h' id='cat_%s'>%s</h2>" % (c, cname))
        out.append(subnav(cats, c))
        for m in SCHOOL_ORDER:
            group = cats.get(c, {}).get(m, [])
            if not group:
                continue
            group.sort(key=lambda s: (s["level"], s["key"]))
            school_name = schools[m]["name"] if m in schools else ("События" if c == "event" else "Без школы")
            out.append("<div class='sec' id='%s_%s'>" % (c, slug(m)))
            out.append("<h2 class='school' data-school='%s' style='background:%s'>%s <span class='cnt'>%d</span></h2>"
                       % (m, school_col(m, schools), school_name, len(group)))
            for sp in group:
                tile = tiles.get(sp["key"])
                name = sp["name"] or (tile and tile["name"]) or sp["key"]
                desc = sp["desc"] or (tile and tile["desc"]) or ""
                longdesc = sp["longdesc"] or (tile and tile["longdesc"]) or ""
                b64 = icon_b64(sp["bigpic"] or sp["icon"] or (tile and tile["bigpic"]), 150)
                lvl = "ур. %d" % sp["level"] if sp["level"] > 0 else ""
                out.append(card_html(m, name, lvl, b64, desc, longdesc, tt_text(sp["tt"]),
                                     [key_name.get(n, n) for n in sp["next"]],
                                     [u for u in sp["units"] if u], ""))
            out.append("</div>")
    out.append("</main>\n<script>%s</script>\n</body>\n</html>" % JS)
    return "\n".join(out)

def category(sp):
    f = sp["flags"]
    if f & SF["SF_OVERLAND_EVENT"]:
        return "event"
    if f & SF["SF_DOMAIN_ABILITY"]:
        return "domain"
    if f & SF["SF_OVERLAND_SPELL"]:
        return "overland"
    return "battle"

def build_units_html(units, schools, spells):
    global schools_global
    schools_global = schools
    # кто призывает: имя существа -> список заклинаний
    summoners = {}
    for sp in spells:
        for u in sp["units"]:
            if u:
                summoners.setdefault(u, []).append(sp["name"] or sp["key"])
    cats = {}
    for un in units:
        if not un["name"] or not un["longdesc"] or not un["magic"]:
            continue
        if "bazoooo" in un["longdesc"].lower():
            continue  # placeholder-текст
        cats.setdefault(un["magic"], []).append(un)
    CATS = [("", "Существа")]
    out = head("Существа Lethal Dreams", schools, CATS)
    out.append("<h2 class='cat-h' id='cat_'>Существа</h2>")
    for m in SCHOOL_ORDER:
        group = cats.get(m, [])
        if not group:
            continue
        group.sort(key=lambda u: u["key"])
        school_name = schools[m]["name"]
        out.append("<div class='sec' id='units_%s'>" % slug(m))
        out.append("<h2 class='school' data-school='%s' style='background:%s'>%s <span class='cnt'>%d</span></h2>"
                   % (m, school_col(m, schools), school_name, len(group)))
        for un in group:
            b64 = icon_b64(un["bigpic"] or un["icon"], 150)
            props = ", ".join(lbl for bit, lbl in CF_LABELS if un["flags"] & bit)
            chain = ", ".join(summoners.get(un["name"], []))
            out.append(card_html(m, un["name"], "", b64, "", un["longdesc"], None, None, None,
                                 props, summoned=chain if chain else None))
            out.append("")
        out.append("</div>")
    out.append("</main>\n<script>%s</script>\n</body>\n</html>" % JS)
    return "\n".join(out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--units-out")
    a = ap.parse_args()
    global DICT
    DICT = load_dict(ROOT / "decompiled_fixed" / "dictionary_rus.py")
    spells, schools, tiles = parse_registrations()
    html_doc = build_spells_html(spells, schools, tiles)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    open(a.out, "w", encoding="utf-8").write(html_doc)
    print("spells page: wrote", a.out, os.path.getsize(a.out), "bytes")
    if a.units_out:
        units = parse_units()
        units_doc = build_units_html(units, schools, spells)
        Path(a.units_out).parent.mkdir(parents=True, exist_ok=True)
        open(a.units_out, "w", encoding="utf-8").write(units_doc)
        n_show = sum(1 for un in units if un["name"] and un["longdesc"] and un["magic"])
        print("units: registered %d, shown %d, wrote %s %d bytes"
              % (len(units), n_show, a.units_out, os.path.getsize(a.units_out)))

if __name__ == "__main__":
    main()
