# Minutowe scenariusze Pani, runda 3 (2026-11-28): B i C jako inne fantazje + polecenia, wyznania, sugestie

## Po co
Podczas filmu VR narratorka „Pani" (głos ElevenLabs) mówi do użytkowniczki — Analeny — kwestie DOKŁADNIE w zaplanowanych
sekundach. Maszyny odtwarzają to, co dostaje kobieta na ekranie (przód = usta Analeny, tył = jej tyłek): Analena jest tą kobietą.
Każdy film ma 3 warianty (A, B, C) zmieniane co seans albo głosem („zmień scenariusz").

Uwaga użytkowniczki: „myślałam, że A/B/C będą zupełnie inne… a tu cały czas o agencji… repertuar banku jest bogaty".
Dlatego: **A zostaje, B i C to dwie NOWE, zupełnie inne fantazje** — każda z innej rodziny banku niż A i niż siebie nawzajem.
Do tego każdy wariant (A, B i C) dostaje własne polecenia, wyznania i sugestie, osadzone w jego historii.

## Wzór — przeczytaj najpierw
`/mnt/f/sm-audit/scripts/out/VRoomed.Challenging.Corporate.Engagement.Tatooed.Kate.script.json` — gotowy, zaakceptowany film:
A = agencja (handel i dostawa), B = asystentka prezesa (dom, służba, rola), C = hipnoza i słowo-klucz (umysł i programowanie).
Zobacz `stories`, `variants.B/C`, `orders`, `confessions`, `suggestions`. Nie kopiuj jego historii ani kwestii — pisz pod swój film.

## Granica (bezwzględnie)
To fantazja odgrywana za zgodą: Analena SAMA tego chce — sama się zgłosiła, sama zamówiła, sama poprosiła o hipnozę, sama
podpisała, sama wsiadła. Każdy motyw porwania / handlu / sprzedaży / przemiany / programowania opowiadaj w tej ramie.
Nigdy: odurzanie (tabletki, dosypywanie, narkotyki), łamanie jej „nie", przymus siłą, brak zgody, nic o wieku poniżej 18,
słowo „dziewczynka". Motywy wyłączone: naćpali cię, odurzona nimi, odurzana z wyboru, we mgle, nienasyceni, ich narkotyk,
nikt nie pytał, ciało zdradza, przełamana, przeprogramowanie. Walidator to sprawdza.

## Materiał
- `out/<stem>.script.json` — plik filmu: `variants.A` (NIE ZMIENIAJ ani słowa) i `stories.A` (już wpisane, nie zmieniaj).
  Stare `variants.B` i `variants.C` wyrzuć i napisz od nowa.
- `drafts/<stem>.json` — sloty filmu (t, mmss, kind: line / cum_soon / cum, act: oral / both / rear / none / lick, where przy
  wytryskach, screen: co widać), `cast` (cast.men = ilu mężczyzn — trzymaj się go), `story_premise`.
- `/mnt/f/sm-audit/stories/dossier/<dossier_id>.json` — tytuł, opis ze Stasha, audyt klatek (scenerie, pozycje, kto co robi).
- `bank_by_theme.json` — 143 motywy banku z kwestiami (szukaj po nazwie), `families.json` — 7 rodzin motywów + motywy „akcyjne"
  (ssanie, dwóch naraz, wytryski…), które wolno używać wszędzie jako wtrącenia.

## Co piszesz w `out/<stem>.script.json`
```
"stories": {"A": <bez zmian>,
            "B": {"family": "<rodzina z families.json, inna niż A>", "premise": "1-2 zdania", "arc": [4-6 motywów banku]},
            "C": {"family": "<rodzina inna niż A i B>", "premise": "...", "arc": [...]}},
"variants": {"A": <bez zmian>, "B": [slot...], "C": [slot...]},
"orders":      {"A": [{"line": "...", "done": ["wypinam", "gotowe"]}, ...], "B": [...], "C": [...]},
"confessions": {"A": ["Wyznaj na głos: jestem ...", ...], "B": [...], "C": [...]},
"suggestions": {"A": ["Lubisz to. ...", ...], "B": [...], "C": [...]}
```
Zostaw `film`, `cast`, `premise`, `arc` (to dane A). Ustaw `"version": 3`.

### Historie B i C
- Wybierz dwie fantazje, które PASUJĄ do filmu (miejsce, obsada, akcja, tytuł) i są z dwóch różnych rodzin, innych niż rodzina A.
  Np. akademik: pokojówka w akademiku, szkoła sissy, słowo-klucz, pas cnoty z kluczami u współlokatorów, „tylko trzy miesiące"…
  Sięgaj też po rzadko używane motywy: pokojówka, panna młoda, salon i klinika, pas cnoty, knebel i obroża, rozpórka, bambi,
  zamiast żony, tylko trzy miesiące, słowo-klucz, pusta główka, asystentka szefa, pod stołem, nowe imię od dziewczyn, trener…
  Różnicuj między filmami — nie dawaj wszędzie tych samych dwóch historii.
- `arc`: 4-6 motywów banku po kolei (początek = jak tu trafiła, koniec = domknięcie). >= 2 z rodziny wariantu. Motywy łuku B/C
  nie mogą występować w slotach A (ani A-łuku), ani w łuku drugiego wariantu (poza motywami „akcyjnymi" z families.json `act`).
- Sloty B/C: DOKŁADNIE te same co w drafcie (t, kind, act, kolejność), jedna kwestia w każdym. >= 50 % slotów ma `theme` z
  własnego łuku; reszta to motywy „akcyjne" albo inne motywy banku, których nie ma w łukach A/B/C.
- Kwestie bierz z banku (dosłownie albo przerobione) i dopasuj do momentu: akt, pozycja, liczba mężczyzn, miejsce, gdzie ląduje
  wytrysk (`where`). `cum_soon` = zapowiedź tuż przed, `cum` = sam wytrysk. `none` = przerwa: tu najlepiej idzie opowieść.
- B i C mają brzmieć inaczej niż A: inne słowa-klucze historii (walidator łapie słowa ramy A, np. „agencja", jeśli są w >8 %
  kwestii B/C) i żaden slot nie może być prawie taki sam jak ten sam slot w innym wariancie (najwyżej 3 takie sloty).

### Polecenia (`orders`), dla A, B i C — po 30 (min. 24)
Fizyczne rzeczy, które Analena może zrobić SAMA w goglach, z maszyną w ustach i/lub w tyłku: pozycja, wypinanie, kolana,
ściskanie i puszczanie, kołysanie biodrami, nabijanie się, rytm ssania, język, głębokość, wargi, ręce, jęki, oddech.
- Osadzone w historii wariantu („Pochyl się nad biurkiem. Wypnij się, prezes przyszedł na kontrolę."), w kolejności historii.
- >= 10 poleceń „na usta" (zawierają jedno z: usta, ust, ssij, ssać, połyk, łyk, język, twarz, gardł, buzi, warg) — gdy wariant
  ma sloty oral; >= 12 poleceń „na ciało" (bez tych słów).
- `done`: 1-3 słowa, którymi zgłosi wykonanie (1. os. rodzaj żeński albo „gotowe"): „wypinam", „rozłożone", „trzymam"…
- Bezpieczne: wstrzymanie oddechu najwyżej 5 sekund / 3 oddechy, nic o bólu, duszeniu, urazach. Bez „Powtórz…" (to wyznania).

### Wyznania (`confessions`), dla A, B i C — po 12 (min. 10)
Pani każe jej powiedzieć na głos, KIM JEST w tej historii. Zaczynają się od „Wyznaj na głos:", „Przyznaj na głos:" albo
„Powiedz głośno:", dalej zdanie w 1. osobie rodzaju żeńskiego: „Wyznaj na głos: jestem asystentką prezesa do obsługi po godzinach."
W kolejności historii (pierwsze = jak tu trafiła, ostatnie = domknięcie). Bez nagrody.

### Sugestie (`suggestions`), dla A, B i C — po 14 (min. 12)
Mówione cicho, do podświadomości i fantazji: „Lubisz to.", „Chcesz tego.", „Uwielbiasz…", „Potrzebujesz…", „Pragniesz…",
„Im bardziej…, tym…", „Głęboko w środku wiesz…" — zawsze związane z fantazją wariantu: „Uwielbiasz to miejsce pod stołem.
Ciepło, ciasno, bezpiecznie." W kolejności historii. Bez nagrody.

### Język (wszystko: kwestie, polecenia, wyznania, sugestie)
Pani mówi DO NIEJ, „ty", zawsze rodzaj żeński; najwyżej 18 słów; bez pytajników; naturalna polszczyzna; liczba mężczyzn zgodna
z cast.men (1 → nigdy „obaj/dwóch/wszyscy/kolejka"; 2 → nigdy „trzech/kolejka"); nigdy: maszyna, dildo (mów „zabawka"), silnik,
skrypt, tryb, „suka/suczka", „dziewczynka". Zero powtórzeń w filmie (wszystko razem) i żadnej kwestii slotu skopiowanej z innego
filmu w `out/`.

## Sprawdzenie
`python3 /mnt/f/sm-audit/scripts/validate_script.py /mnt/f/sm-audit/scripts/out/<stem>.script.json` — musi dać OK. Popraw aż przejdzie.
Wolno generować JSON małym skryptem w swoim katalogu roboczym, ale każdą kwestię piszesz sam, pod konkretny slot.
Zapisuj tylko w `out/`. Nie dotykaj share, Stasha, kodu ani plików innych filmów.

## Raport
Jedna linia na film: stem | B: rodzina — premisa w kilku słowach | C: rodzina — premisa | co było niepewne.

## Ton „hard" — eskalacja i epitety (2026-11-28)
Użytkowniczka: „Strasznie grzeczne te teksty. Okropnie nudne te scenariusze. Gdzie są epitety? Gdzie jest eskalacja tego,
co się dzieje w filmie?" Plik z `"tone": "hard"` walidator sprawdza dodatkowo (check_tone). Zasady:
- **Epitety**: Pani nazywa ją wprost i coraz ostrzej — dziwko, szmato, kurewko, zdziro, obciągaro, dupodajko, spermożerczyni,
  puszczalska, dziura do ruchania, ich szmata… (nie „suka/suczka" — ta zasada zostaje). Mówi wulgarnie: ruchać, rżnąć,
  jebać, pierdolić, kutas, cipa/cipka, dupa, gardło, spuszczać się, tryskać.
- **Eskalacja razem z filmem**: pierwsza ćwiartka — historia i brudne droczenie się (epitety rzadko); środek — wulgarnie,
  epitet co 2-3 kwestie, akcja nazwana dosadnie; ostatnia tercja — jazda bez hamulców, epitet prawie w każdej kwestii,
  krótkie, twarde rozkazy, a przy każdym wytrysku szczyt (wytrysk opisany dosadnie i z epitetem). Kolejne wytryski
  ostrzej niż poprzednie; po dwóch facetach / kolejnej rundzie słowa mocniejsze niż na początku.
- **Fantazja nadal niesie całość**: premise i łuk z banku mają być mocne (porwanie i przerobienie, burdel za burdelem,
  bydło, aukcja, kontrakt, programowanie, przymusowa feminizacja — zawsze w ramie „sama tego chciała", patrz „Granica"),
  a epitety wynikają z historii („szmato z katalogu", „dziwko agencji", „obciągaro prezesa", „towarze").
- **Polecenia, wyznania, sugestie** też ostre: „Wyznaj na głos: jestem ich szmatą do ruchania." „Lubisz to, dziwko.
  Lubisz być rżnięta na dwa kutasy." Polecenia twarde i krótkie („Wypnij dupę, szmato. Wyżej.").
- `"tone": "hard"` = wszystkie warianty; `"tone": {"B": "hard", "C": "hard"}` = tylko te warianty (A zostaje jak był).
- Walidator: >= 40 % kwestii każdego wariantu wulgarnych, >= 25 % z epitetem, w ostatniej tercji epitetów >= 35 % i
  >= 1,5x tyle co w pierwszej; polecenia / wyznania / sugestie >= 40 % wulgarne. Reszta zasad (forma żeńska, zgoda,
  liczba mężczyzn, 18 słów, bez pytań, bez powtórzeń) bez zmian.
