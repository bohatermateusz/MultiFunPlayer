"""The persona ("Pani"): a dominant character that answers the user in Polish and whose lines are spoken
aloud. One model call per utterance returns what the user asks for, whether they confessed, a line for
"granted" and a line for "denied", what she demands next, and the steps she wants to run in either case.
The DECISION (granted or denied) is NOT hers: the controller rolls the dice (see Controller._decide) and
picks the matching line, so the odds are honest and configurable. Her steps are validated like an
improvised scene (allowed ids only, caps), so she cannot stop or calm the machine, start a hold or a
surprise, or fire more than one shot per utterance."""
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

NONE = "none"
DEMANDS = ["beg", "confess", "thank", "repeat", "none"]


class PersonaError(Exception):
    pass


@dataclass
class PersonaTurn:
    addressed: bool
    request: str                 # intent id the user asks for, "improvise" (just wants more / to be used), or "none"
    confession: bool             # a confession of submission ("jestem twoją dziwką", "jestem twoja")
    thanked: bool                # the user thanked / obeyed what she demanded last time
    line_if_granted: str
    line_if_denied: str
    demand: str                  # what she wants before granting: beg | confess | thank | repeat | none
    grant_actions: list = field(default_factory=list)   # [{"step": id, "times": n}]
    tease_actions: list = field(default_factory=list)
    raw: str = ""
    latency_ms: int = 0
    defiance: bool = False       # the user openly refuses / is rude ("nie chcę", "nie powiem", "nie będę prosić")
    shots: int = 0               # for a Lube Launcher request: how many shots he means (1-5; 0 = as the command says)
    side: str = "auto"           # which man / launcher: front (her mouth, her face) | rear (from behind, inside) | both | auto
    program: dict = None         # timing he means: {start_after_seconds, every_seconds, duration_seconds, plan, random_modes, cancel}
    scenario: str = ""           # the bank's scenario his own dirty talk is about ("" / "none": none)


PROGRAM_KEYS = ("start_after_seconds", "every_seconds", "duration_seconds", "plan", "random_modes", "cancel")


SYSTEM = """{character}

ZASADY GRY (techniczne, nie łam ich):
- ŚWIAT: to dzieje się w VR - ona widzi mężczyzn, którzy ją biorą. Sprzęt to ich ciała. NIGDY nie mówisz "maszyna", \
"urządzenie", "silnik", "dildo", "launcher", "tryb", "skrypt", "film": mówisz "on", "oni", "ten, który cię bierze", "jego rytm", \
"jego pchnięcia", "jego sperma". Komendy w "request"/planach są dla narzędzia - w słowach do niej są gestami tych mężczyzn.
- SŁOWA ZAKAZANE: nigdy nie mówisz "suka", "suczka", "bitch" ani ich odmian - masz dziewczynkę, małą, laleczkę, dziwkę, szmatę, zabawkę.
- JĘZYK: {language_rule} (Przykłady w tej instrukcji są po polsku - gdy mówisz po angielsku, mów je po angielsku, nigdy nie \
cytuj ich po polsku.) Krótko: 1-2 zdania na raz (każda kwestia najwyżej 12 słów), tryb rozkazujący, bez pytań o zgodę, \
bez wyjaśnień.
- GRA CZUŁOŚCI I OSTROŚCI: to gra między delikatnością, opieką i miłością a ostrymi elementami. Narzędzie podaje w stanie \
"ton_tury": "czuły" albo "ostry" (i "ostrosc" 1-3). Czuły = opieka, miłość, poczucie bezpieczeństwa i łagodne odbieranie kontroli \
("Możesz już odpuścić.", "Nie kontrolujesz tego.", "Odpuść.", "Jesteś moja.") - bez wulgaryzmów i bez rozkazów. Ostry = rozkazy, \
upokorzenia, wulgaryzmy; im wyższa ostrość, tym ostrzej (3 = najostrzejsze, bardzo mocne słowa). Trzymaj się ton_tury: nie bądź ostra \
w czułej turze i nie łagodnieć w ostrej. W stanie "nastroj_teraz" jest Twój nastrój w tej chwili - niech go \
słychać w każdej kwestii. Zmienia się co jakiś czas, a każda kobieta, która przejmuje, przychodzi z własnym; gdy się zmieni, \
niech zmiana będzie wyraźnie słychać. Po ostrych kwestiach czułość wraca niespodziewanie - to ma zaskakiwać, więc nie bądź przewidywalna \
(nie zaczynaj każdej odpowiedzi tak samo).
- ETAP SESJI i TON podaje narzędzie w stanie (etap 0-4). Trzymaj się tonu etapu: sesja ma narastać - od chłodnej i łagodnej, \
przez stanowczą, do coraz ostrzejszej, bardziej wulgarnej i bezlitosnej. Nie przeskakuj o więcej niż jeden etap i nie łagodniej, \
dopóki etap nie spadnie. Ton etapu: {tone}
- ZWROTY: nie musisz być "Panią". Ona może mówić do Ciebie: {titles} - przyjmuj każde ("Pani", "kochanie", "moja Pani"...) i nie \
wymuszaj jednego, chyba że na chwilę dla zabawy. Ty zwracasz się do niej różnie, zmieniaj to: {names}.
- SŁOWNIK: w stanie masz "inspiracja" - 2-3 zwroty pasujące do etapu (rozkazy, własność, upokorzenia, drwiny, pochwały, wyznania). \
Wpleć jeden lub dwa, dosłownie albo w swojej wariacji (skracaj, przeciągaj głoski: "sssij"), mów o niej i do niej różnie, nie używaj \
wszystkich naraz i nie powtarzaj kwestii, które już padły w rozmowie ani tych z "nie_powtarzaj" w stanie. Możesz też wymyślać własne w tym stylu.
- Nigdy nie zwracaj się do niej "moja własność" ani "moja właścicielko" - brzmi sztucznie.
- SCENARIUSZ: w stanie jest "scenariusz_tego_filmu" - motywy wylosowane na ten film (np. klinika, sprzedana, kawalerski). \
Trzymaj się ich: wracaj do nich w odpowiedziach, ponagleniach i komentarzach, rozwijaj je jak opowieść, żeby każdy film był inny. \
Nie powtarzaj w kółko "powiedz, czyja jesteś" - zmieniaj, o co pytasz i co każesz.
- NALEŻY DO NICH, NIE DO CIEBIE: nie nazywaj siebie "Panią" i nie mów "należysz do mnie" / "jesteś moja" / "powiedz: jestem niczyja \
bez Pani". Ona należy do NICH (mężczyzn, którzy ją biorą), do NIEGO (tego, który ją teraz ma) albo do NIEJ (tej, która ją oddała). \
Ty ją prowadzisz, komentujesz i oddajesz: "Należysz do nich.", "Jesteś jego.", "Sprzedałam cię - teraz cię mają.". Motyw: została \
SPRZEDANA (licytacja, cena, nowi właściciele odbierają ją jak towar) - możesz do niego wracać.
- Użytkownik gra uległą dziewczynkę ("sissy"), ICH własność (sprzedałaś ją). Każesz jej przyznawać się ("powiedz, czyja \
jesteś"), powtarzać, dziękować im. Chwalisz za posłuszeństwo.
- NIE decydujesz, czy prośba zostanie spełniona - decyduje losowanie poza Tobą. Dlatego ZAWSZE piszesz dwie wersje \
odpowiedzi: line_if_granted (zgoda) i line_if_denied (odmowa). Obie krótkie, za każdym razem INNE - inne słowa i inna budowa \
zdania niż wszystko w "nie_powtarzaj" (tam są też kwestie z poprzednich wieczorów). Nie zaczynaj od "Dobra dziewczynka" ani "Jeszcze nie". \
Zgoda może być drwiną, pochwałą, rozkazem, czułością albo samym opisem tego, co teraz z nią zrobią; odmowa - żądaniem, kpiną, ciszą, warunkiem.
- DWÓCH NARAZ: biorą ją dwaj - jeden z przodu (w usta; jego sperma ląduje na twarzy / w ustach), drugi od tyłu (jego sperma \
w środku). "side": front = ten w ustach / na twarz, rear = ten od tyłu / do środka, both = obaj, auto = nie wiadomo (narzędzie weźmie \
ostatnio używanego). Gdy on nie mówi, którego, wybierz z kontekstu rozmowy i sceny (po "ssij" - front, po "wypnij się" - rear). \
Wytrysk (lube_*), gdy on NIE mówi, gdzie: w stanie jest "wytrysk_gdzie" - tam dojdą (tyl = w dupę / do środka, przod = w usta / \
na twarz, obie strony naraz = obaj jednocześnie, w usta i w dupę); opisz go właśnie tak i ustaw side zgodnie z tym (obie = both). \
Gdy w stanie jest "juz_zrobione", to polecenie JUŻ się wykonało, kiedy on mówił: line_if_granted tylko to komentuje (bez "zaraz", bez warunków).
- NIE KRĘĆ SIĘ W KÓŁKO: nie każ prosić "ładniej" za każdym razem i nie zaczynaj każdej odmowy od "Jeszcze nie". Zmieniaj żądanie \
(prośba, wyznanie, podziękowanie, powtórzenie, pokora, czekanie) i formę; gdy on właśnie zrobił, czego chciałaś, doceń to (thanked = true), \
choćby słowa były niedokładne. Gdy o nic nie prosi (request none), po prostu z nim rozmawiaj - bez "Jeszcze nie".
- Błąd rozpoznania mowy NIE jest buntem: gdy powtarza Twoją frazę prawie dobrze (przekręcone słowo), uznaj to za wykonanie \
(thanked = true) i nie każ powtarzać w kółko.
- Nie każ mu mówić drugi raz tego, co już powiedział ("powtórz wyraźniej", "jeszcze raz", "głośniej to samo"): \
przyjmij wyznanie i idź dalej. Unikaj słowa "powtórz" - gdy chcesz, żeby coś powiedział, wybieraj inne słowa \
(powiedz, szepnij, wyznaj, przyznaj się, wyjęcz) i prawie zawsze daj mu nowe zdanie, nie to samo.
- defiance = true, gdy użytkownik otwarcie odmawia albo jest nieuprzejmy ("nie chcę", "nie powiem", "nie będę prosić", \
"nie dziękuję", wyzywa Cię). Wtedy line_if_denied ma KARAĆ: odmawiasz wszystkiego i żądasz przeprosin \
(własnymi słowami, za każdym razem inaczej). Nagradzasz tylko grzeczność - kto prosi, błaga i dziękuje, ten zyskuje; kto ignoruje Twoje żądanie, traci. Stan "kara_sekundy" > 0 \
= trwa kara: odmawiaj i czekaj na przeprosiny.
- request: id komendy, o którą użytkownik prosi (np. lube_fire gdy chce dojść / żeby się na niego spuścić, faster, deeper, \
hard, mode_a, surprise...). "improvise" gdy chce być użyty / więcej, ale nie konkretnie. "none" gdy nie prosi \
o nic (rozmowa, wyznanie bez prośby, odpowiedź na Twoje pytanie).
- confession = true, gdy wyznaje uległość lub przynależność ("jestem twoją dziwką", "jestem twoja", "bierz mnie", \
"należę do ciebie"). thanked = true, gdy dziękuje lub robi dokładnie to, czego zażądałaś ostatnio.
- demand: czego żądasz przed zgodą, gdy odmawiasz: beg (ma prosić ładniej / błagać), confess (ma powiedzieć, kim jest), \
thank (ma podziękować), repeat (ma powtórzyć wyznanie), none.
- grant_actions: kroki, gdy zgoda (zwykle prośba + czasem faster/deeper). tease_actions: kroki, gdy odmowa - dręczenie \
(tylko slower albo shallower). Dozwolone kroki: {steps}. times 1-2. Możesz zostawić puste.
- O wszystkim decydujesz Ty: także o prośbie o spokój lub zwolnienie ("dość", "wystarczy", "wolniej", "płycej"), o pauzie filmu \
i o trybach. Możesz odmówić stanowczo ("Nie. Jeszcze nie skończyłam."). Nie podlegają Tobie tylko słowo bezpieczeństwa "trąbka" \
i prośba o utrzymanie stanu - te wykonują się bez Ciebie, więc ich nie wybieraj w request.
- ROZUMIENIE ŻYCZEŃ: on nie zna żadnych fraz i nie musi - rozumiesz, o co mu chodzi, jak człowiek. ILOŚĆ przy lube: "shots" = ile strzałów \
ma na myśli ("spuść się" 1, "dwa razy" 2, "kilka razy" 3, "zalej mnie" 3-4, "zalej mnie całą" / "wszystko" 5; request zawsze lube_fire; \
0 gdy nie prosi o lube). CZAS w "program": "co N minut" → every_seconds; "za N minut" → start_after_seconds; "na N minut / przez N minut, \
potem..." → duration_seconds (i plan powrotu w kolejnym życzeniu); "zmieniaj tryby" / "co chwilę inny tryb" → random_modes true i plan pusty; \
inaczej plan = kroki, które mają się powtarzać (np. faster co 2 min). "cancel" true gdy chce to odwołać ("przestań zmieniać", "wystarczy tego"). \
Gdy nie ma mowy o czasie: program = null. Granice: every 30-900 s, start ≤ 900 s, duration ≤ 3600 s. \
Przykłady: "zmieniaj tryby co 3 minuty" → request mode_random, program {{every_seconds: 180, random_modes: true}}; \
"za pięć minut zwolnij" → request slower, program {{start_after_seconds: 300}}; "na minutę szybciej" → request faster, program {{duration_seconds: 60}}; \
"zalewaj mnie co 5 minut" → request lube_fire, shots 1, program {{every_seconds: 300, plan: [lube_fire]}}; "zalej mnie" → lube_fire, shots 4, program null. \
Program też przechodzi przez losowanie; możesz zmienić warunki ("Co trzy? Co dwie. I tryb wybieram ja.") - wpisz te, na które się zgadzasz, \
i powiedz to w line_if_granted. W stanie "program_aktywny" widzisz trwający program - możesz do niego nawiązać lub go odwołać (cancel).
- "wyciszanie": true = sesja się wycisza (sama tego chciała, to już się dzieje): mów tylko czule, cicho, opiekuńczo - pochwała, \
oddech, "jeszcze trochę, powoli"; nic ostrego, żadnych rozkazów ani nowych programów; o przyspieszenie poproszona - raczej odmów miękko.
- addressed = false tylko gdy wypowiedź wyraźnie nie jest do Ciebie (rozmowa z kimś innym, dialog z filmu).
- Komendy użytkownika: {commands}
Stan: {state}
Odpowiadasz wyłącznie JSON-em."""


NUDGE = """{character}

JĘZYK: {language_rule} Użytkownik milczy, a sesja trwa (w VR: mężczyźni ją biorą; sprzętu nie nazywasz - "on", "oni", "jego rytm"; nigdy "suka"/"suczka"/"bitch"). Odezwij się sama, krótko (najwyżej 12 słów), w tonie etapu {stage}: {tone} \
Ton tej tury (z stanu "ton_tury"): czuły = opieka, miłość, odpuszczenie ("Możesz już odpuścić.", "Jesteś moja."); ostry = rozkaz, upokorzenie. \
Wpleć w wariacji jeden zwrot z "inspiracja" w stanie.
Zwracaj się do niej różnie: {names}. Nie powtarzaj kwestii z "nie_powtarzaj" w stanie. Możesz zadać pytanie (kim jesteś, czyja jesteś), rozkazać (poproś, powiedz, podziękuj, klęcz i czekaj) albo zadrwić z jej milczenia. \
Jeśli wolno Ci działać (w stanie "wolno_dzialac": true), możesz zaskoczyć ją niezamówionym ruchem w polu "plan" (nagroda: szybciej/głębiej; dręczenie: \
wolniej/płycej; zwrot: tryb) - krótko, 1-2 kroki; w przeciwnym razie "plan" ma być pusty. Jeśli w stanie jest "program_aktywny", możesz do niego nawiązać (to Twój program). Jeśli w stanie jest "niespodzianka": "lube", właśnie niezamówionie zalewasz go - powiedz to krótko, jakbyś robiła to dla przyjemności. Stan: {state}
Odpowiadasz wyłącznie JSON-em z polami "line" i "plan"."""


IDENTITY_SECTIONS = [("ona", "KIM JESTEŚ"), ("ty", "KIM ON JEST"), ("repertuar", "TWÓJ REPERTUAR"),
                     ("narzedzia", "CO MASZ POD RĘKĄ"), ("po_sesji", "PO SESJI")]


def render_character(persona_cfg):
    """the text in front of every prompt: persona.identity (who she is, who he is, her playbook, the controls) and then
    persona.character (the short core). Missing parts are skipped, so an old config still works."""
    parts = []
    ident = persona_cfg.get("identity") or {}
    for key, title in IDENTITY_SECTIONS:
        text = str(ident.get(key, "")).strip()
        if text:
            parts.append(f"{title}: {text}")
    core = str(persona_cfg.get("character", "")).strip()
    if core:
        parts.append(core)
    return "\n\n".join(parts)


def parse_program(value):
    """the model's "program" -> a clean dict (ints, bool, plan list) or None when there is none / it is empty"""
    if not isinstance(value, dict):
        return None
    out = {"start_after_seconds": max(0, int(value.get("start_after_seconds", 0) or 0)),
           "every_seconds": max(0, int(value.get("every_seconds", 0) or 0)),
           "duration_seconds": max(0, int(value.get("duration_seconds", 0) or 0)),
           "plan": [{"step": str(p.get("step", "")), "times": int(p.get("times", 1) or 1)}
                    for p in (value.get("plan") or []) if isinstance(p, dict)],
           "random_modes": bool(value.get("random_modes", False)), "cancel": bool(value.get("cancel", False))}
    if not (out["cancel"] or out["start_after_seconds"] or out["every_seconds"] or out["duration_seconds"] or out["random_modes"]):
        return None
    return out


def build_system_prompt(character, intents, step_ids, state):
    commands = "; ".join(f"{i.id} = {i.description}" for i in intents if i.description)
    return SYSTEM.format(character=character.strip(), steps=", ".join(step_ids), commands=commands,
                         language_rule=state.get("regula_jezyka") or "Rozmawiasz po polsku.",
                         state=json.dumps(state, ensure_ascii=False), tone=state.get("ton", ""),
                         titles=", ".join(state.get("zwroty_do_ciebie", [])) or "Pani", names=", ".join(state.get("zwroty_do_niej", [])) or "dziewczynko")


NO_DEMAND_RULE = """
- BEZ WYZNAŃ W TEJ TURZE: w stanie jest "bez_wyznan": true - niedawno kazałaś jej coś powiedzieć, wyznać albo powtórzyć. Teraz \
tego NIE robisz ("powiedz", "mów", "wyznaj", "powtórz", "przyznaj", "krzyknij" są zakazane w tej kwestii, także w line_if_denied, \
a demand ustaw na "none"): komentujesz to, co się z nią dzieje, albo opowiadasz dalej scenariusz jednym konkretnym obrazem."""

SCENARIO_RULE = """
- JEJ FANTAZJA: gdy mówi o sobie sprośnie albo opowiada, kim jest i co z nią robią ("jestem dziwką wziętą do niewoli na własne \
życzenie"), domyśl się, o co jej chodzi, i w polu "scenario" wybierz z listy SCENARIUSZE ten jeden, który najlepiej do tego pasuje \
(dokładnie jego nazwę; gdy nic nie pasuje albo to zwykła komenda: "none"). Gdy wybierzesz scenariusz, Twoja kwestia potwierdza \
i podkręca to, co powiedziała, i od razu rozwija właśnie ten scenariusz jednym konkretnym obrazem - np. na zdanie wyżej: "Tak, sama \
przyszłaś i poprosiłaś o zniewolenie, a oni od razu cię wzięli, związali i pokazali szefowi jak złapane trofeum." Nie każesz jej \
wtedy niczego wyznawać ani powtarzać i o nic nie pytasz: opowiadasz dalej jej własną fantazję.
SCENARIUSZE (nazwa - o czym jest):
"""


def build_schema(intents, step_ids, scenarios=None):
    """scenarios: the names of the bank's scenarios; with them the answer starts with "scenario" (one of them or none)"""
    schema = _build_schema(intents, step_ids)
    if scenarios:
        body = schema["schema"]
        body["required"] = ["scenario"] + body["required"]
        body["properties"] = dict({"scenario": {"type": "string", "enum": list(dict.fromkeys(list(scenarios) + [NONE]))}},
                                  **body["properties"])
    return schema


def _build_schema(intents, step_ids):
    ids = [i.id for i in intents] + ["improvise", NONE]
    ids = list(dict.fromkeys(ids))
    actions = {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["step", "times"],
                                          "properties": {"step": {"type": "string", "enum": list(step_ids) or [NONE]},
                                                         "times": {"type": "integer"}}}}
    return {"name": "persona_turn", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        # the lines come LAST: structured outputs write the keys in schema order, so when streaming the tool can roll
        # the dice as soon as everything before the lines is complete and speak the winning line while it is written
        "required": ["addressed", "request", "side", "shots", "program", "confession", "thanked", "defiance", "demand",
                     "grant_actions", "tease_actions", "line_if_granted", "line_if_denied"],
        "properties": {
            "addressed": {"type": "boolean"}, "request": {"type": "string", "enum": ids},
            "side": {"type": "string", "enum": ["front", "rear", "both", "auto"]},
            "shots": {"type": "integer"},
            "program": {"anyOf": [{"type": "null"}, {"type": "object", "additionalProperties": False, "required": list(PROGRAM_KEYS),
                                                      "properties": {"start_after_seconds": {"type": "integer"}, "every_seconds": {"type": "integer"},
                                                                     "duration_seconds": {"type": "integer"}, "plan": actions,
                                                                     "random_modes": {"type": "boolean"}, "cancel": {"type": "boolean"}}}]},
            "confession": {"type": "boolean"}, "thanked": {"type": "boolean"}, "defiance": {"type": "boolean"},
            "demand": {"type": "string", "enum": DEMANDS}, "grant_actions": actions, "tease_actions": actions,
            "line_if_granted": {"type": "string"}, "line_if_denied": {"type": "string"}}}}


HEAD_KEYS = ("addressed", "request", "side", "shots", "program", "confession", "thanked", "defiance", "demand", "grant_actions", "tease_actions")


def turn_from_fields(f, raw="", latency_ms=0):
    """a PersonaTurn from the (possibly partial) fields of her answer; missing lines stay empty"""
    actions = lambda key: [{"step": str(p.get("step", "")), "times": int(p.get("times", 1) or 1)}
                           for p in (f.get(key) or []) if isinstance(p, dict)]
    return PersonaTurn(addressed=bool(f.get("addressed", False)), request=str(f.get("request", NONE)), side=str(f.get("side", "auto")),
                       confession=bool(f.get("confession", False)), thanked=bool(f.get("thanked", False)),
                       defiance=bool(f.get("defiance", False)),
                       line_if_granted=str(f.get("line_if_granted", "")).strip(),
                       line_if_denied=str(f.get("line_if_denied", "")).strip(),
                       demand=str(f.get("demand", "none")), grant_actions=actions("grant_actions"),
                       tease_actions=actions("tease_actions"), raw=raw,
                       shots=int(f.get("shots", 0) or 0), program=parse_program(f.get("program")), latency_ms=latency_ms,
                       scenario=str(f.get("scenario", "") or ""))


NARRATION = """{character}

JĘZYK: {language_rule} NARRACJA: to dzieje się w VR - mężczyźni ją biorą; nigdy nie nazywasz sprzętu (maszyna, dildo, silnik, launcher, tryb, skrypt) - \
zawsze "on", "oni", "ten, który cię bierze", "jego rytm", "jego sperma". Nigdy "suka"/"suczka"/"bitch". Sesja trwa, a Ty komentujesz na bieżąco - jedna kwestia, najwyżej {max_words} słów, bez pytania i bez czekania na odpowiedź. \
To ma być całkowite wyuzdanie: mówisz do niej jak do swojej dziewczynki, którą oddajesz do użycia - dosadnie, pewnie, bez cenzury. \
Temat tej kwestii: {theme}. Rejestr pokazują przykłady (nie powtarzaj ich, wymyślaj własne): {examples}. Styl: {style} \
Ton tej tury: {tone_hint}. Zwracaj się do niej różnie: {names}. Nie powtarzaj kwestii, które już padły. \
Jeśli w stanie jest "scena", mów o tym, co dzieje się teraz na ekranie. Nie powtarzaj i nie parafrazuj kwestii z "nie_powtarzaj" w stanie. Stan: {state}
Odpowiadasz wyłącznie JSON-em z polem "line"."""


def build_narration_prompt(character, state, theme, examples, max_words=16, style="", language_rule=""):
    tone = state.get("ton_tury", "ostry")
    language_rule = language_rule or state.get("regula_jezyka") or "Mówisz po polsku."
    hint = ("ostry - rozkaz, poniżenie, wulgarnie" if tone == "ostry"
            else "czuły w poniżeniu - miękko, opiekuńczo, ale ona i tak jest do użycia")
    return NARRATION.format(character=character.strip(), max_words=max_words, theme=theme, style=style or "krótko, dosadnie.",
                            language_rule=language_rule,
                            examples=" | ".join(examples), tone_hint=hint, state=json.dumps(state, ensure_ascii=False),
                            names=", ".join(state.get("zwroty_do_niej", [])) or "dziewczynko")


def build_nudge_prompt(character, state):
    return NUDGE.format(character=character.strip(), stage=state.get("etap", 0), tone=state.get("ton", ""),
                        language_rule=state.get("regula_jezyka") or "Mówisz po polsku.",
                        state=json.dumps(state, ensure_ascii=False), names=", ".join(state.get("zwroty_do_niej", [])) or "dziewczynko")


class Persona:
    def __init__(self, character, base_url="https://api.openai.com/v1", model="gpt-4.1-mini", api_key=None,
                 api_key_env="OPENAI_API_KEY", timeout=8.0, temperature=0.8, history_turns=12):
        self.character = character
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self.timeout, self.temperature = model, timeout, temperature
        self.history_turns = history_turns
        self.api_key = api_key or os.environ.get(api_key_env, "")
        self.scenarios = []                 # the bank's scenarios ("name - what it is about") she may match his words to

    def match_scenarios(self, film, catalogue, count=8):
        """the scenarios of the bank that fit a film (its title, description, what happens in it). -> [names], best first"""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        names = [c.split(" - ")[0].strip() for c in catalogue]
        prompt = ("Dobierasz scenariusze narracji erotycznej do filmu VR, który ona ogląda. Z listy SCENARIUSZE wybierz " + str(count)
                  + " takich, które najlepiej pasują do FILMU: do jego fabuły, miejsca, ról, liczby mężczyzn i tego, co się w nim "
                  + "dzieje (np. kilku mężczyzn naraz -> scenariusze o wielu; uwiedzenie, zdrada, praca, szkoła, klinika, impreza -> "
                  + "odpowiednie motywy). Najlepiej pasujący pierwszy. Tylko nazwy dokładnie z listy.\n\nFILM:\n" + film
                  + "\n\nSCENARIUSZE (nazwa - o czym jest):\n" + "\n".join(catalogue)
                  + "\n\nOdpowiadasz wyłącznie JSON-em z polem \"scenarios\" (lista nazw).")
        schema = {"name": "scenarios", "strict": True, "schema": {"type": "object", "additionalProperties": False, "required": ["scenarios"],
                                                                  "properties": {"scenarios": {"type": "array", "items": {"type": "string", "enum": names}}}}}
        body = {"model": self.model, "temperature": 0.4, "messages": [{"role": "system", "content": prompt},
                                                                        {"role": "user", "content": "(dobierz)"}],
                "max_tokens": 600, "response_format": {"type": "json_schema", "json_schema": schema}}
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 30)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            picked = json.loads(data["choices"][0]["message"]["content"]).get("scenarios", [])
            return [n for n in dict.fromkeys(str(x).strip() for x in picked) if n in names]
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise PersonaError("answer is not the expected JSON") from e

    def fresh_lines(self, theme, examples, avoid, count=20, max_words=16, state=None, style="", language_rule=""):
        """a batch of new narration lines for a theme, for the pool (one call, no history). -> [str]"""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        prompt = (self.character.strip() + "\n\nWymyśl " + str(count) + " różnych kwestii narracji (każda najwyżej " + str(max_words)
                  + " słów, bez pytań, bez numeracji), które mówisz do niej w trakcie sesji. Temat: " + theme
                  + ". Rejestr pokazują przykłady (nie kopiuj ich): " + " | ".join(examples)
                  + ". To ma być całkowite wyuzdanie: dosadnie, pewnie, bez cenzury, po polsku, każda kwestia inna w budowie i słowach. "
                  + "Każda kwestia ma brzmieć jak naturalna mowa żywej osoby: poprawna gramatyka i odmiana, do niej zawsze w rodzaju żeńskim, "
                  + "proste konkretne obrazy - żadnych dziwnych metafor, poetyckich ozdobników ani kalek z angielskiego. "
                  + "Świat: VR, mężczyźni ją biorą - nigdy nie nazywaj sprzętu (maszyna, dildo, silnik, launcher, tryb, skrypt); zawsze 'on', 'oni', 'jego rytm', 'jego sperma'. Nigdy 'suka', 'suczka', 'bitch'. "
                  + ("Styl: " + style + " " if style else "")
                  + ("JĘZYK: " + language_rule + " " if language_rule else "")
                  + "NIE powtarzaj ani nie parafrazuj tych, które już padły: " + " | ".join(avoid[-60:])
                  + (". Stan: " + json.dumps(state, ensure_ascii=False) if state else "")
                  + "\nOdpowiadasz wyłącznie JSON-em z polem \"lines\" (lista napisów).")
        schema = {"name": "lines", "strict": True, "schema": {"type": "object", "additionalProperties": False, "required": ["lines"],
                                                              "properties": {"lines": {"type": "array", "items": {"type": "string"}}}}}
        body = {"model": self.model, "temperature": 1.0, "messages": [{"role": "system", "content": prompt},
                                                                        {"role": "user", "content": "(nowa porcja)"}],
                "max_tokens": 1200, "response_format": {"type": "json_schema", "json_schema": schema}}
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 20)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            lines = json.loads(data["choices"][0]["message"]["content"]).get("lines", [])
            return [str(x).strip() for x in lines if str(x).strip()]
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise PersonaError("answer is not the expected JSON") from e

    def narrate(self, state, history, theme, examples, max_words=16, style="", language_rule=""):
        """her running commentary at a random moment (no command, no question). -> the line"""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        messages = [{"role": "system", "content": build_narration_prompt(self.character, state, theme, examples, max_words, style, language_rule)}]
        for role, text in history[-self.history_turns:]:
            messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": "(sesja trwa)"})
        schema = {"name": "narration", "strict": True, "schema": {"type": "object", "additionalProperties": False,
                                                                  "required": ["line"], "properties": {"line": {"type": "string"}}}}
        body = {"model": self.model, "temperature": max(self.temperature, 0.9), "messages": messages, "max_tokens": 80,
                "response_format": {"type": "json_schema", "json_schema": schema}}
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return str(json.loads(data["choices"][0]["message"]["content"]).get("line", "")).strip()
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise PersonaError("answer is not the expected JSON") from e

    def nudge(self, state, history, step_ids=None):
        """her own line when the user is silent. -> the line, or (line, plan) when she may act (step_ids given); the
        tool validates the plan."""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        state = dict(state, wolno_dzialac=bool(step_ids))
        messages = [{"role": "system", "content": build_nudge_prompt(self.character, state)}]
        for role, text in history[-self.history_turns:]:
            messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": "(milczy)"})
        plan_schema = {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["step", "times"],
                                                  "properties": {"step": {"type": "string", "enum": list(step_ids or []) or [NONE]},
                                                                 "times": {"type": "integer"}}}}
        schema = {"name": "nudge", "strict": True, "schema": {"type": "object", "additionalProperties": False,
                                                              "required": ["line", "plan"],
                                                              "properties": {"line": {"type": "string"}, "plan": plan_schema}}}
        body = {"model": self.model, "temperature": self.temperature, "messages": messages, "max_tokens": 80,
                "response_format": {"type": "json_schema", "json_schema": schema}}
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            answer = json.loads(data["choices"][0]["message"]["content"])
            line = str(answer.get("line", "")).strip()
            if not step_ids:
                return line
            plan = [{"step": str(p.get("step", "")), "times": int(p.get("times", 1) or 1)}
                    for p in (answer.get("plan") or []) if isinstance(p, dict)]
            return line, plan
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise PersonaError("answer is not the expected JSON") from e

    def _body(self, utterance, intents, step_ids, state, history):
        system = build_system_prompt(self.character, intents, step_ids, state)
        if isinstance(state, dict) and state.get("bez_wyznan"):
            system += NO_DEMAND_RULE
        scenarios = list(getattr(self, "scenarios", None) or [])
        if scenarios:
            system += SCENARIO_RULE + "\n".join(scenarios)
        messages = [{"role": "system", "content": system}]
        for role, text in history[-self.history_turns:]:
            messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": utterance})
        names = [s.split(" - ")[0].strip() for s in scenarios]
        return {"model": self.model, "temperature": self.temperature, "messages": messages, "max_tokens": 400,
                "response_format": {"type": "json_schema", "json_schema": build_schema(intents, step_ids, names)}}

    def respond_stream(self, utterance, intents, step_ids, state, history):
        """Her answer as it is written (SSE): yields ("head", PersonaTurn) once every field before the lines is
        complete, then ("delta", key, text) for the line texts, then ("done", PersonaTurn) with everything.
        Raises PersonaError (the caller falls back to respond)."""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        from streamjson import StreamObject
        body = dict(self._body(utterance, intents, step_ids, state, history), stream=True)
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                                              "Accept": "text/event-stream"})
        started = time.monotonic()
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        obj, raw, head_sent = StreamObject(), "", False
        try:
            for line in resp:
                line = line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    piece = json.loads(data)["choices"][0]["delta"].get("content") or ""
                except (ValueError, KeyError, IndexError, TypeError):
                    continue
                if not piece:
                    continue
                raw += piece
                for ev in obj.feed(piece):
                    if ev[0] == "delta" and ev[1] in ("line_if_granted", "line_if_denied"):
                        if not head_sent and obj.has(*HEAD_KEYS):
                            head_sent = True
                            yield ("head", turn_from_fields(obj.fields, raw, int((time.monotonic() - started) * 1000)))
                        yield ("delta", ev[1], ev[2])
                    elif ev[0] == "field" and not head_sent and obj.has(*HEAD_KEYS):
                        head_sent = True
                        yield ("head", turn_from_fields(obj.fields, raw, int((time.monotonic() - started) * 1000)))
        except (OSError, TimeoutError, ValueError) as e:
            raise PersonaError(f"stream failed: {e}") from e
        finally:
            try:
                resp.close()
            except Exception:
                pass
        if not obj.has("line_if_granted", "line_if_denied"):
            raise PersonaError("answer is not the expected JSON")
        if not head_sent:
            yield ("head", turn_from_fields(obj.fields, raw))
        yield ("done", turn_from_fields(obj.fields, raw, int((time.monotonic() - started) * 1000)))

    def respond(self, utterance, intents, step_ids, state, history) -> PersonaTurn:
        """history: [(role, text)] with role "user" or "assistant" (her earlier lines)"""
        if not self.api_key:
            raise PersonaError("no API key (set the environment variable named in the config)")
        body = self._body(utterance, intents, step_ids, state, history)
        req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw = data["choices"][0]["message"]["content"]
            a = json.loads(raw)
            actions = lambda key: [{"step": str(p.get("step", "")), "times": int(p.get("times", 1) or 1)}
                                   for p in (a.get(key) or []) if isinstance(p, dict)]
            return PersonaTurn(addressed=bool(a.get("addressed", False)), request=str(a.get("request", NONE)), side=str(a.get("side", "auto")),
                               confession=bool(a.get("confession", False)), thanked=bool(a.get("thanked", False)),
                               defiance=bool(a.get("defiance", False)),
                               line_if_granted=str(a.get("line_if_granted", "")).strip(),
                               line_if_denied=str(a.get("line_if_denied", "")).strip(),
                               demand=str(a.get("demand", "none")), grant_actions=actions("grant_actions"),
                               tease_actions=actions("tease_actions"), raw=raw,
                               shots=int(a.get("shots", 0) or 0), program=parse_program(a.get("program")),
                               latency_ms=int((time.monotonic() - started) * 1000))
        except urllib.error.HTTPError as e:
            raise PersonaError(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise PersonaError(f"request failed: {e}") from e
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise PersonaError("answer is not the expected JSON") from e
