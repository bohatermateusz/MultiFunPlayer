"""Gap-audit follow-up 2026-11-28: one dossier per film (read-only sources) for writing <stem>.story.json.
Sources: Stash dump (stash_all.json), src/<stem>.timeline.json + scenes.json (copied from the share),
../findings/NN.json (frame audit notes), ../sheets/NN/manifest.json. Output: dossier/NN.json"""
import json, glob, os, re, collections
import os
HERE = os.path.dirname(os.path.abspath(__file__))
VC = os.path.dirname(HERE) + os.sep                                   # tools/voice-control/
# the work folder (drafts/, out/, bank_by_theme.json, stories/dossier/ ...): FILM_SCRIPTS_WORK, else F:\sm-audit
WORK = os.environ.get("FILM_SCRIPTS_WORK") or next((p for p in ("/mnt/f/sm-audit", "F:/sm-audit") if os.path.isdir(p)), "F:/sm-audit")
R = WORK.rstrip("/\\") + "/"
stash = {s['files'][0]['basename']: s for s in json.load(open(R + 'stories/stash_all.json'))['data']['findScenes']['scenes'] if s['files']}
written = {l.split('|')[0].strip()[:50] for l in open(R + 'fantasy_all.log', encoding='utf-8') if 'napisów' in l}
f = lambda s: f"{int(s)//60:02d}:{int(s)%60:02d}"
def num(x):
    m = re.match(r'\s*(\d+)', str(x)); return int(m.group(1)) if m else None
n = 0
for man in sorted(glob.glob(R + 'sheets/*/manifest.json')):
    m = json.load(open(man)); fid, stem = m['id'], m['stem']
    if stem[:50] not in written: continue
    tl = json.load(open(R + f'stories/src/{stem}.timeline.json', encoding='utf-8'))
    sc = json.load(open(R + f'stories/src/{stem}.scenes.json', encoding='utf-8'))
    st = stash.get(sc['film']) or {}
    fr = [x for x in sc.get('frames') or [] if x.get('status') == 'ok']
    sex = [(s['start'], s['end']) for s in sc['scenes'] if s['kind'] != 'none']
    ppl = [p for p in (num(x.get('people')) for x in fr if any(a <= x['t'] < b for a, b in sex)) if p]
    cam = collections.Counter(str(x.get('camera')).lower()[:10] for x in fr).most_common(3)
    setting = collections.Counter(str(x.get('setting')).lower()[:40] for x in fr).most_common(5)
    fnd = {}
    if os.path.exists(R + f'findings/{fid}.json'):
        d = json.load(open(R + f'findings/{fid}.json'))
        fnd = {'notes': d.get('notes'), 'corrections': [f"{f(c['start'])}-{f(c['end'])} {c['kind']}: {c.get('why','')[:220]}" for c in d.get('corrections') or []]}
    acts = []
    for it in tl.get('intervals') or []:
        acts.append({'od': f(it['start']), 'do': f(it['end']), 'akt': it['kind'], 'nazwy': (it.get('names') or [])[:4],
                     'fungen': (it.get('fungen') or [])[:3], 'opis': ((it.get('summaries') or [''])[0] or '')[:200],
                     'wytryski': [f"{f(c['t'])} {c['where']}" for c in it.get('cum') or []]})
    actions = []
    for x in fr[::max(1, len(fr)//25)]:
        actions.append(f"{f(x['t'])} {x.get('action','')[:110]}")
    doss = {'id': fid, 'stem': stem, 'film': sc['film'], 'minuty': round(sc['duration'] / 60),
            'stash': {'title': st.get('title'), 'studio': (st.get('studio') or {}).get('name'), 'date': st.get('date'), 'details': st.get('details'),
                      'tags': [t['name'] for t in st.get('tags') or []], 'performers': [f"{p['name']} ({p.get('gender')})" for p in st.get('performers') or []],
                      'markers': [f"{f(x['seconds'])} {x['title'] or x['primary_tag']['name']}" for x in st.get('scene_markers') or []]},
            'obsada_z_klatek': {'osoby_w_kadrze_p75': sorted(ppl)[int(len(ppl)*.75)] if ppl else None,
                                'udzial_klatek_4plus': round(sum(1 for p in ppl if p >= 4) / max(1, len(ppl)), 2),
                                'kamera': cam, 'miejsca': setting},
            'fungen_rozdzialy': [f"{f(c['start'])} {c['label']}" for c in sc.get('fungen_chapters') or []],
            'przebieg': acts, 'wytryski': [f"{f(c['t'])} {c['where']}" for c in tl.get('cum') or []],
            'czasy_s': tl.get('totals'), 'audyt_klatek': fnd, 'probki_opisu_klatek': actions}
    json.dump(doss, open(R + f'stories/dossier/{fid}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    n += 1
print(n, 'dossiers')
