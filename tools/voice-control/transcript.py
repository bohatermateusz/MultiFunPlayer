"""The conversation of a day as plain text, from voice_log.jsonl (everything he said as it was recognised, everything
she said, every command and what became of it):

    python transcript.py                -> today, written to transcripts/<date>.txt
    python transcript.py 2026-11-26     -> that day
    python transcript.py 2026-11-26 -   -> to the screen

ON = what the recognition heard from him; ONA = her line; in brackets what the tool did with it."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OWN = {"[narration]": "narracja", "[silence]": "ponaglenie", "[key]": "klawisz"}


def render(rows):
    out, last = [], None
    for r in rows:
        t = r.get("time", "")[11:]
        said, heard = r.get("say"), (r.get("transcript") or "").strip()
        status, intent, detail = r.get("status", ""), r.get("intent") or "", r.get("detail") or ""
        minute = t[:5]
        if last is not None and minute != last and _gap(rows, r) > 90:
            out.append("")
            out.append(f"        ... {int(_gap(rows, r) // 60)} min ciszy ...")
            out.append("")
        last = minute
        own = next((label for mark, label in OWN.items() if heard.startswith(mark)), None)
        if own is None and heard:
            note = status + (f" {intent}" if intent else "") + (f": {detail}" if detail and status != "talk" else "")
            dropped = r.get("machine_request_dropped") or r.get("mode_request_dropped")
            if dropped:
                note += f"; model chciał '{dropped}' - nie wykonano"
            if r.get("scenario"):
                note += f"; scenariusz z jego słów: {r['scenario']}"
            out.append(f"{t}  ON:  {heard}   [{note}]")
        if said:
            about = []
            if r.get("theme"):
                about.append(str(r["theme"]).split(" - ")[0])
            if r.get("story"):
                about.append({"film": "z filmu", "bank": "z banku", "his words": "z jego słów"}.get(r["story"], r["story"]))
            if own:
                about.insert(0, own)
            out.append(f"{t}  ONA: {said}" + (f"   ({', '.join(about)})" if about else ""))
    return "\n".join(out) + "\n"


def _gap(rows, r):
    i = rows.index(r)
    if i == 0:
        return 0
    try:
        a = time.mktime(time.strptime(rows[i - 1]["time"], "%Y-%m-%d %H:%M:%S"))
        b = time.mktime(time.strptime(r["time"], "%Y-%m-%d %H:%M:%S"))
        return b - a
    except (KeyError, ValueError):
        return 0


def load(day, path=None):
    rows = []
    with open(path or os.path.join(HERE, "voice_log.jsonl"), encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("time", "")).startswith(day):
                rows.append(r)
    return rows


def main(argv):
    day = argv[1] if len(argv) > 1 else time.strftime("%Y-%m-%d")
    rows = load(day)
    if not rows:
        print(f"nothing logged on {day}")
        return 1
    text = f"Rozmowa {day}: {len(rows)} wpisów, {rows[0]['time'][11:]} - {rows[-1]['time'][11:]}\n\n" + render(rows)
    if len(argv) > 2 and argv[2] == "-":
        sys.stdout.write(text)
        return 0
    os.makedirs(os.path.join(HERE, "transcripts"), exist_ok=True)
    target = os.path.join(HERE, "transcripts", day + ".txt")
    with open(target, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{len(rows)} entries -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
