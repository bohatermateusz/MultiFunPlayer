"""python3 validate_script.py [out/<stem>.script.json ...]  -> exit 1 on errors. Checks a film's minute script against its draft."""
import json, re, sys, glob, os, collections
import os
HERE = os.path.dirname(os.path.abspath(__file__))
VC = os.path.dirname(HERE) + os.sep                                   # tools/voice-control/
# the work folder (drafts/, out/, bank_by_theme.json, stories/dossier/ ...): FILM_SCRIPTS_WORK, else F:\sm-audit
WORK = os.environ.get("FILM_SCRIPTS_WORK") or next((p for p in ("/mnt/f/sm-audit", "F:/sm-audit") if os.path.isdir(p)), "F:/sm-audit")
R = WORK.rstrip("/\\") + "/"
R = R + 'scripts/'
BANK = {k.lower() for k in json.load(open(R + 'bank_by_theme.json', encoding='utf-8'))['themes']}
MASC = re.compile(r"\b(\w+łeś|\w+łbyś|byłeś|sam\s+(się|to|chciał)|oboje|\w+liście|zadowolony|gotowy|posłuszny|grzeczny chłopiec)\b", re.I)
BANNED = re.compile(r"(maszyn|dildo|silnik|launcher|\btryb\b|skrypt|\bsuk[aię]\b|suczk|bitch|nastolat|dziecko|dziecięc|uczennic|\bmałolat|mała dziewczynka|dziewczynk)", re.I)
MEN1 = re.compile(r"\b(dwóch|dwaj|obaj|obu|trzech|czterech|wszyscy|kolejka|kolejce|ekipa|oni dwaj)\b", re.I)
MEN2 = re.compile(r"\b(trzech|czterech|pięciu|kolejka|kolejce|cała ekipa|wszyscy trzej)\b", re.I)
ACTS = {"oral", "both", "rear", "lick", "none"}
# 2026-11-28: the fantasy always stays her own choice (consensual role play): no drugging, no broken "no"
EXCLUDED = {"naćpali cię", "odurzona nimi", "odurzana z wyboru", "we mgle", "nienasyceni", "nikt nie pytał", "ciało zdradza",
            "przełamana", "przeprogramowanie", "ich narkotyk"}
NOCONSENT = re.compile(r"(naćpa|narkoty|tabletk|dosypa|odurz|pigułk|wbrew (twojej )?woli|bez (twojej )?zgody|nikt cię nie pytał o zgodę|twoje .?nie.? nic nie znaczy|siłą|zmusz)", re.I)
KINDS = {"line", "plot", "act", "cum_soon", "cum"}
# 2026-11-28 (user: "A/B/C mialy byc zupelnie inne"): every variant is its own fantasy from a different family of the bank
import difflib
FAM = json.load(open(os.path.join(HERE, 'families.json'), encoding='utf-8'))
FAMILY = {t.lower(): f for f, ts in FAM['families'].items() for t in ts}
ACTTH = {t.lower() for t in FAM['act']}
_bank = json.load(open(R + 'bank_by_theme.json', encoding='utf-8'))['themes']
_df = collections.Counter()
_all = [l for v in _bank.values() for l in v['lines']]
for l in _all: _df.update({w[:5] for w in re.findall(r"\w{6,}", l.lower())})
GENERIC = {w for w, c in _df.items() if c > 0.004 * len(_all)}


def stems(text):
    return {w[:5] for w in re.findall(r"\w{6,}", text.lower())} - GENERIC


def others(path):
    out = collections.Counter()
    for q in glob.glob(R + 'out/*.script.json'):
        if os.path.abspath(q) == os.path.abspath(path): continue
        try:
            for v in json.load(open(q, encoding='utf-8')).get('variants', {}).values():
                out.update({' '.join(str(x.get('line') or '').split()).lower() for x in v})
        except Exception: pass
    return out


MOUTH = ("usta", "ust", "ssij", "ssać", "połyk", "łyk", "język", "twarz", "gardł", "buzi", "warg")
OPENERS = ("Wyznaj na głos:", "Przyznaj na głos:", "Powiedz głośno:")


def check_extras(d, err, men, seen):
    """her orders (with done words), confessions ("Wyznaj na głos: ...") and suggestions ("Lubisz to.") per variant"""
    V = d.get('variants') or {}
    O, C, S = d.get('orders') or {}, d.get('confessions') or {}, d.get('suggestions') or {}
    for name in ('A', 'B', 'C'):
        slots = V.get(name) or []
        oral = any(x.get('act') == 'oral' for x in slots)
        orders = O.get(name) or []
        if len(orders) < 24: err.append(f"orders.{name}: >= 24 orders, got {len(orders)}")
        front = sum(any(w in str(o.get('line', '')).lower() for w in MOUTH) for o in orders)
        if oral and front < 10: err.append(f"orders.{name}: >= 10 orders for the mouth (the film has oral), got {front}")
        if len(orders) - front < 12: err.append(f"orders.{name}: >= 12 body orders (no mouth words), got {len(orders) - front}")
        for o in orders:
            if not isinstance(o, dict) or not o.get('line') or not isinstance(o.get('done', []), list):
                err.append(f"orders.{name}: each order is {{line, done: [words]}}: {o}"); continue
            if str(o['line']).lower().startswith('powtórz'): err.append(f"orders.{name}: no 'Powtórz' orders (that is a confession): {o['line']}")
        conf = C.get(name) or []
        if len(conf) < 10: err.append(f"confessions.{name}: >= 10, got {len(conf)}")
        for c in conf:
            if not str(c).startswith(OPENERS): err.append(f"confessions.{name}: must start with one of {OPENERS}: {c}")
        sug = S.get(name) or []
        if len(sug) < 12: err.append(f"suggestions.{name}: >= 12, got {len(sug)}")
        for line in [str(o.get('line', '')) for o in orders if isinstance(o, dict)] + [str(x) for x in conf] + [str(x) for x in sug]:
            line = " ".join(line.split())
            tag = f"extras.{name}"
            if not line: err.append(f"{tag}: empty"); continue
            if len(line.split()) > 18: err.append(f"{tag}: {len(line.split())} words: {line}")
            if '?' in line: err.append(f"{tag}: no questions: {line}")
            if MASC.search(line): err.append(f"{tag}: not feminine: {line}")
            if BANNED.search(line): err.append(f"{tag}: banned word: {line}")
            if NOCONSENT.search(line): err.append(f"{tag}: no-consent / drug wording: {line}")
            if men == 1 and MEN1.search(line): err.append(f"{tag}: one man in the film: {line}")
            if men == 2 and MEN2.search(line): err.append(f"{tag}: two men in the film: {line}")
            if line.lower() in seen: err.append(f"{tag}: said twice in the film: {line}")
            seen[line.lower()] += 1


def check_stories(d, err):
    S = d.get('stories') or {}
    V = d.get('variants') or {}
    if sorted(S) != ['A', 'B', 'C']: err.append("stories must have A, B, C: {family, premise, arc}"); return
    fams = []
    for name, st in S.items():
        f = st.get('family')
        if f not in FAM['families']: err.append(f"stories.{name}.family must be one of {list(FAM['families'])}")
        fams.append(f)
        if not st.get('premise'): err.append(f"stories.{name}.premise missing")
        arc = [a.lower() for a in st.get('arc') or []]
        if not 4 <= len(arc) <= 6: err.append(f"stories.{name}.arc: 4-6 bank themes, got {len(arc)}")
        for a in arc:
            if a not in BANK: err.append(f"stories.{name}.arc theme not in bank: {a}")
            if a in EXCLUDED: err.append(f"stories.{name}.arc theme excluded: {a}")
        if sum(FAMILY.get(a) == f for a in arc) < (1 if name == 'A' else 2): err.append(f"stories.{name}: >= 2 arc themes must be from its family {f}")
        slots = V.get(name) or []
        if slots and sum(str(x.get('theme') or '').lower() in arc for x in slots) < 0.5 * len(slots):
            err.append(f"{name}: < 50 % of slots tell its own arc")
    if len(set(fams)) != 3: err.append(f"the three variants need three different families, got {fams}")
    own = {n: {a.lower() for a in S[n].get('arc') or []} - ACTTH for n in S}
    for x in S:
        for y in S:
            if x >= y: continue
            both = own[x] & own[y]
            if both: err.append(f"stories {x} and {y} share story themes {sorted(both)}")
    for x in S:
        for y in S:
            if x == y: continue
            stray = [s.get('mmss', s.get('t')) for s in V.get(y) or [] if str(s.get('theme') or '').lower() in own[x]]
            if stray: err.append(f"{y} uses {x}'s story themes in {len(stray)} slots (t {stray[:5]})")
            xl = [str(s.get('line') or '') for s in V.get(x) or []]
            yl = [str(s.get('line') or '') for s in V.get(y) or []]
            if not xl or not yl: continue
            frame = {w for w in stems(S[x].get('premise', '')) if sum(w in stems(l) for l in xl) >= 0.15 * len(xl)}
            for w in sorted(frame):
                k = sum(w in stems(l) for l in yl)
                if k > 0.08 * len(yl): err.append(f"{y} keeps {x}'s frame word '{w}...' in {k}/{len(yl)} lines: tell another story")
            if x < y:
                close = [f"{a.get('t')}" for a, b in zip(V[x], V[y]) if difflib.SequenceMatcher(None, str(a.get('line')).lower(), str(b.get('line')).lower()).ratio() > 0.6]
                if len(close) > 3: err.append(f"{x}/{y}: {len(close)} slots say nearly the same thing (t {close[:6]})")


def check(path):
    err = []
    try:
        d = json.load(open(path, encoding='utf-8'))
    except Exception as e:
        return [f"bad JSON: {e}"], 0
    stem = os.path.basename(path)[:-len('.script.json')]
    dp = R + f'drafts/{stem}.json'
    if not os.path.exists(dp): return [f"no draft {dp}"], 0
    dr = json.load(open(dp, encoding='utf-8'))
    if d.get('film') != dr['film']: err.append(f"film must be {dr['film']}")
    if not d.get('premise'): err.append("premise missing")
    arc = (d.get('stories') or {}).get('A', {}).get('arc') or d.get('arc') or []
    if not 4 <= len(arc) <= 6: err.append(f"arc: 4-6 bank themes, got {len(arc)}")
    for a in arc:
        if a.lower() not in BANK: err.append(f"arc theme not in bank: {a}")
        if a.lower() in EXCLUDED: err.append(f"arc theme excluded (no consent / drugs): {a}")
    men = (d.get('cast') or {}).get('men')
    if not isinstance(men, int): err.append("cast.men must be an int")
    V = d.get('variants') or {}
    if sorted(V) != ['A', 'B', 'C']: err.append(f"variants must be A, B, C (got {sorted(V)})")
    seen = collections.Counter()
    n = 0
    for name, slots in V.items():
        if len(slots) != len(dr['slots']): err.append(f"{name}: {len(slots)} slots, draft has {len(dr['slots'])}"); continue
        in_arc = 0
        for s, ds in zip(slots, dr['slots']):
            tag = f"{name} {ds['mmss']}"
            if abs(float(s.get('t', -1)) - ds['t']) > 0.6 or s.get('kind') != ds['kind'] or s.get('act') != ds['act']:
                err.append(f"{tag}: t/kind/act must match the draft ({ds['t']}, {ds['kind']}, {ds['act']})"); continue
            line = " ".join(str(s.get('line') or '').split())
            th = str(s.get('theme') or '')
            if not line: err.append(f"{tag}: empty line"); continue
            if th.lower() not in BANK: err.append(f"{tag}: theme not in bank: {th}")
            if th.lower() in EXCLUDED: err.append(f"{tag}: theme excluded (no consent / drugs): {th}")
            if NOCONSENT.search(line): err.append(f"{tag}: no-consent / drug wording: {line}")
            if th.lower() in {a.lower() for a in ((d.get('stories') or {}).get(name) or {}).get('arc') or arc}: in_arc += 1
            n += 1
            seen[line.lower()] += 1
            w = len(line.split())
            if w > 18: err.append(f"{tag}: {w} words: {line}")
            if '?' in line: err.append(f"{tag}: no questions: {line}")
            if MASC.search(line): err.append(f"{tag}: not feminine: {line}")
            if BANNED.search(line): err.append(f"{tag}: banned word: {line}")
            if men == 1 and MEN1.search(line): err.append(f"{tag}: one man in the film: {line}")
            if men == 2 and MEN2.search(line): err.append(f"{tag}: two men in the film: {line}")
        if slots and in_arc < 0.5 * len(slots): err.append(f"{name}: only {in_arc}/{len(slots)} slots tell the arc (>= 50 %)")
    for line, c in seen.items():
        if c > 1: err.append(f"repeated {c}x in the film: {line}")
    check_stories(d, err)
    check_extras(d, err, men, collections.Counter(seen))
    elsewhere = others(path)
    rep = [l for l in seen if l in elsewhere]
    if rep: err.append(f"{len(rep)} lines also in other films' scripts, e.g. {rep[0]}")
    return err, n


files = sys.argv[1:] or sorted(glob.glob(R + 'out/*.script.json'))
bad = 0
for f in files:
    e, n = check(f)
    if e: bad += 1
    print(('OK  ' if not e else 'ERR ') + os.path.basename(f) + f" ({n} lines)", *['\n   ' + x for x in e[:25]], *(['\n   ...'] if len(e) > 25 else []))
sys.exit(1 if bad else 0)
