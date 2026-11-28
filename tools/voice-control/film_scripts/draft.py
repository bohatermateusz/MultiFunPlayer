"""Drafts for the per-film minute scripts (2026-11-28). Read-only on the sources.
  bank_by_theme.json : every bank theme of Pani (commands.json narration.themes) -> {about, stage, acts, lines[]}
                       (lines_pool.json incl. harsher-level keys + narration.pool.seed), and scene seed lines per act.
  drafts/<stem>.json : slots (t, kind, act, what is on screen) from the film's timeline + the film dossier."""
import json, glob, os, re
import os
HERE = os.path.dirname(os.path.abspath(__file__))
VC = os.path.dirname(HERE) + os.sep                                   # tools/voice-control/
# the work folder (drafts/, out/, bank_by_theme.json, stories/dossier/ ...): FILM_SCRIPTS_WORK, else F:\sm-audit
WORK = os.environ.get("FILM_SCRIPTS_WORK") or next((p for p in ("/mnt/f/sm-audit", "F:/sm-audit") if os.path.isdir(p)), "F:/sm-audit")
R = WORK.rstrip("/\\") + "/"
c = json.load(open(VC + 'commands.json', encoding='utf-8'))
n = c['persona']['narration']
pool = json.load(open(VC + 'lines_pool.json', encoding='utf-8'))
seed = (n.get('pool') or {}).get('seed') or {}
stage = {x.strip().lower(): int(k) for k, v in (n.get('theme_stages') or {}).items() for x in v}
acts_of = {}
for act, names in (n['scene'].get('act_themes') or {}).items():
    for x in names: acts_of.setdefault(x.strip().lower(), []).append(act)
bank = {}
for t in n['themes']:
    name = t.split(' - ')[0].strip()
    lines = []
    for src in (pool, seed):
        for k, v in src.items():
            if k.split(' || ')[0].split(' - ')[0].strip().lower() == name.lower() and isinstance(v, list):
                lines += [str(x) for x in v]
    bank[name] = {'about': t.split(' - ', 1)[1] if ' - ' in t else '', 'stage': stage.get(name.lower(), n.get('default_theme_stage', 2)),
                  'acts': acts_of.get(name.lower(), []), 'lines': list(dict.fromkeys(lines))}
scene_seed = {act: list(dict.fromkeys(x for lv in v.values() for x in lv)) for act, v in (n['scene'].get('seed') or {}).items()}
json.dump({'themes': bank, 'scene_lines': scene_seed}, open(R + 'scripts/bank_by_theme.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('bank themes', len(bank), 'lines', sum(len(b['lines']) for b in bank.values()), '| scene acts', {k: len(v) for k, v in scene_seed.items()})

ACT = {'oral': 'oral', 'rear': 'rear', 'both': 'both', 'none': 'none'}
f = lambda s: f"{int(s)//60:02d}:{int(s)%60:02d}"
doss = {json.load(open(p, encoding='utf-8'))['stem']: p for p in glob.glob(R + 'stories/dossier/*.json')}
made = 0
for tlp in sorted(glob.glob(R + 'scripts/src/*.timeline.json')) + [R + 'trois/VRDome.Fantasy.a.Trois.Lexy.Emerald.timeline.json']:
    stem = os.path.basename(tlp)[:-len('.timeline.json')]
    if stem not in doss: continue                       # films without video on the share have no dossier
    tl = json.load(open(tlp, encoding='utf-8'))
    dur = float(tl['duration'])
    iv = tl.get('intervals') or []
    def at(t):
        it = next((i for i in iv if i['start'] <= t < i['end']), None)
        return it
    cums = sorted(tl.get('cum') or [], key=lambda c: c['t'])
    slots = []
    for c_ in cums:
        slots.append({'t': round(max(0.0, c_['t'] - 8), 1), 'kind': 'cum_soon', 'where': c_['where']})
        slots.append({'t': round(c_['t'] + 1, 1), 'kind': 'cum', 'where': c_['where']})
    busy = [s['t'] for s in slots]
    t = 8.0
    while t < dur - 10:
        if all(abs(t - b) >= 12 for b in busy): slots.append({'t': t, 'kind': 'line'})
        t += 30.0
    slots.sort(key=lambda s: s['t'])
    clean = []
    for s in slots:                                     # two cums close together: keep the later "soon" out of the earlier cum's way
        if clean and s['t'] - clean[-1]['t'] < 6 and s['kind'] == 'cum_soon': continue
        clean.append(s)
    for s in clean:
        it = at(s['t'] + 3)
        s['act'] = ACT.get((it or {}).get('kind'), 'none')
        mins = [m for m in (it or {}).get('minutes') or [] if m['start'] <= s['t'] < m['end']]
        s['screen'] = ((it or {}).get('summaries') or [''])[0][:140]
        if mins and mins[0].get('action_en'): s['screen'] += ' | ' + str(mins[0]['action_en'])[:120]
        s['mmss'] = f(s['t'])
    d = json.load(open(doss[stem], encoding='utf-8'))
    out = {'film': tl['film'], 'stem': stem, 'dossier_id': d['id'], 'minutes': round(dur / 60), 'duration': dur,
           'story_premise': None, 'slots': clean}
    sp = R + f'stories/out/{stem}.story.json'
    if os.path.exists(sp):
        st = json.load(open(sp, encoding='utf-8')); out['story_premise'] = st.get('premise'); out['cast'] = st.get('cast')
    json.dump(out, open(R + f'scripts/drafts/{stem}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    made += 1
print('drafts', made)
