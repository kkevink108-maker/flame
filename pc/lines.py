"""Reads the potential lines of the cube window's AFTER result and checks them
against a line target (e.g. 2 lines of item drop / mesos).

Uses RapidOCR (pip install rapidocr-onnxruntime), loaded the first time it's needed.
"""
import re

import cv2

# name -> (label, kinds that count, lines needed)
TARGETS = {
    "off": ("OFF", (), 0),
    "drop1": ("1 DROP", ("drop",), 1),
    "drop2": ("2 DROP", ("drop",), 2),
    "drop3": ("3 DROP", ("drop",), 3),
    "meso1": ("1 MESO", ("meso",), 1),
    "meso2": ("2 MESO", ("meso",), 2),
    "dropmeso2": ("2 DROP/MESO", ("drop", "meso"), 2),
    "dropmeso3": ("3 DROP/MESO", ("drop", "meso"), 3),
    "pick": ("PICK 3 LINES", (), 3),          # the three lines chosen in the dialog (LINE_TYPES)
}
# targets from older versions: name -> (new name, lines also need a CP gain)
OLD_TARGETS = {"drop1cp": ("drop1", True), "drop2cp": ("drop2", True), "meso1cp": ("meso1", True)}
ORDER = list(TARGETS)

# Line types for "PICK 3 LINES": key -> (short label, dropdown label)
LINE_TYPES = {
    "any": ("ANY", "Any line"),
    "att": ("ATT", "ATT %"),
    "matt": ("MATT", "Magic ATT %"),
    "boss": ("BOSS", "Boss Damage %"),
    "ied": ("IED", "Ignore DEF %"),
    "dmg": ("DMG", "Damage %"),
    "anystat": ("STAT", "Any stat % (STR/DEX/INT/LUK/All Stats)"),
    "str": ("STR", "STR %"),
    "dex": ("DEX", "DEX %"),
    "int": ("INT", "INT %"),
    "luk": ("LUK", "LUK %"),
    "allstat": ("ALL", "All Stats %"),
    "hp": ("HP", "Max HP %"),
    "critdmg": ("CDMG", "Critical Damage %"),
    "critrate": ("CRIT", "Critical Rate %"),
    "cd": ("CD", "Skill Cooldown"),
    "drop": ("DROP", "Item Drop Rate"),
    "meso": ("MESO", "Mesos Obtained"),
}
PRESETS = {
    "Emblem / weapon: 3 ATT": ["att", "att", "att"],
    "Emblem / weapon: 3 Magic ATT": ["matt", "matt", "matt"],
    "Secondary: ATT / BOSS / ATT": ["att", "boss", "att"],
    "Secondary: Magic ATT / BOSS / Magic ATT": ["matt", "boss", "matt"],
    "Weapon: ATT / ATT / BOSS": ["att", "att", "boss"],
    "Weapon: ATT / ATT / IED": ["att", "att", "ied"],
    "Accessory: 1 Drop + 2 stat": ["drop", "anystat", "anystat"],
}

_ocr = None
last_raw = []


def available():
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def lines_box(det, which=-1):
    """Where the potential lines are: above the number box (cube window only)."""
    x, y, w, h = det.boxes[which]
    s = det.scale
    return int(x - 12 * s), int(y - 125 * s), int(w + 27 * s), int(73 * s)


def read_lines(frame, det, which=-1):
    """Text of each potential line of a result, top to bottom."""
    x, y, w, h = lines_box(det, which)
    crop = frame[max(0, y):y + h, max(0, x):x + w]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    res, _ = _engine()(big)
    global last_raw
    last_raw = [r[1] for r in sorted(res or [], key=lambda r: r[0][0][1])]   # as read (roll log)
    texts = [tidy(t) for t in _rows(res or [])]
    # Drop specks/icons the reader picked up ("D", "U", "0"). A real line has a number
    # or real words (some are cut off without one: "HP Recovery Items and Skills..").
    return [t for t in texts
            if len(t) >= 4 and (any(c.isdigit() for c in t) or sum(c.isalpha() for c in t) >= 6)]


def _rows(res):
    """The reader can return one line in pieces ("Ignore" + "Defense +40%", the grade icon
    as "U"). Join pieces whose middles are at the same height, left to right."""
    boxes = []
    for quad, text, *_ in res:
        ys = [p[1] for p in quad]
        xs = [p[0] for p in quad]
        boxes.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), text))
    boxes.sort()
    rows = []
    for yc, h, x, text in boxes:
        if rows and abs(yc - rows[-1]["y"]) < 0.5 * max(h, rows[-1]["h"]):
            rows[-1]["parts"].append((x, text))
        else:
            rows.append({"y": yc, "h": h, "parts": [(x, text)]})
    return [" ".join(t for _, t in sorted(r["parts"])) for r in rows]


def tidy(text):
    """Drop the line's grade icon the reader picks up as a stray character ("0 ", "@ ")."""
    t = text.strip()
    head, _, rest = t.partition(" ")
    if rest and len(head) <= 1:
        t = rest.strip()
    return re.sub(r"^8TR\b", "STR", t)


def kind(text):
    """'drop', 'meso' or None. Lenient: the reader sometimes mixes up 0/o and similar."""
    t = re.sub(r"[^a-z]", "", text.lower().replace("0", "o"))
    if "drop" in t or "itemdr" in t:
        return "drop"
    if "meso" in t or "obtained" in t or "btained" in t:
        return "meso"
    return None


def _attack(t):
    """'Attack Power' / 'ATT', also as the reader sometimes misspells it ('Atack', 'P0wer')."""
    return any(w in t for w in ("att", "atk", "atack", "atac", "power"))


def line_types(text):
    """Every LINE_TYPES key one potential line counts as (a line can be several,
    e.g. "All Stats: +9%" is both allstat and anystat)."""
    low = re.sub(r"(?<![a-z])s?8tr\b", "str", text.lower())     # "8TR" / "S8TR" = STR
    t = re.sub(r"[^a-z]", "", low.replace("0", "o"))
    pct = "%" in text
    out = {"any"}
    k = kind(text)
    if k:
        out.add(k)
    if "cooldown" in t:
        out.add("cd")
    if "chance" in t:                   # "5% chance to ignore 20% damage" etc: none of the below
        return out
    if "boss" in t and pct:
        out.add("boss")
    elif ("ignore" in t or t.startswith("defense")) and pct:
        out.add("ied")
    elif "crit" in t and "dam" in t and pct:
        out.add("critdmg")
    elif "crit" in t and "rate" in t and pct:
        out.add("critrate")
    elif "magic" in t and _attack(t) and pct:
        out.add("matt")
    elif _attack(t) and pct:
        out.add("att")
    elif "damage" in t and pct:
        out.add("dmg")
    elif "allstat" in t and pct:
        out |= {"allstat", "anystat"}
    elif ("maxhp" in t or t.startswith("hp")) and pct:
        out.add("hp")
    elif pct:
        for stat in ("str", "dex", "int", "luk"):
            if re.match(rf"^\W*{stat}\b", low):
                out |= {stat, "anystat"}
    return out


def check_pick(pick, texts, ordered=False):
    """Do the lines match the three picked types? Any order unless ordered.
    -> (met, how many picked lines matched at best)."""
    from itertools import permutations
    types = [line_types(t) for t in texts]
    if len(types) < len(pick):
        types += [set()] * (len(pick) - len(types))
    orders = [tuple(range(len(types)))] if ordered else permutations(range(len(types)), len(pick))
    best = 0
    for order in orders:
        hit = sum(want in types[i] for want, i in zip(pick, order))
        best = max(best, hit)
        if hit == len(pick):
            return True, hit
    return False, best


def pick_label(pick):
    return "/".join(LINE_TYPES.get(k, ("?",))[0] for k in pick)


def target_label(target, pick=None):
    if target == "pick":
        return pick_label(pick or [])
    return TARGETS[target][0]


def check(target, texts, pick=None, ordered=False):
    """-> (met, count, kinds of each line)."""
    if target == "pick":
        met, hit = check_pick(pick or ["any"] * 3, texts, ordered)
        return met, hit, [sorted(line_types(t) - {"any"}) for t in texts]
    _, wanted, need = TARGETS[target]
    kinds = [kind(t) for t in texts]
    count = sum(k in wanted for k in kinds)
    return need > 0 and count >= need, count, kinds
