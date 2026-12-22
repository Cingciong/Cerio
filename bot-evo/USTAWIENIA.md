# bot-evo: ustawienia i wyniki testów (2026-11-04)

Wartości domyślne są w `bot-evo/defaults.json` (sekcje `evolution`, `score`, `network`). Menu TRENING czyta je stamtąd. Szablon "Duży 30 min" w menu ustawia to samo co poniżej, plus stop po 30 minutach.

## Ustawienia domyślne (najlepsze w testach)

### Ewolucja

| ustawienie | wartość | uwagi |
|---|---|---|
| pop | 200 | botów w generacji |
| levels | 4 | poziomów na ocenę jednego bota |
| levelHold | 5 | przez 5 generacji te same poziomy (uczciwsze porównanie) |
| gens | 1000 | |
| minutes | 0 | limit czasu, 0 = brak (szablon: 30) |
| sigma | 0.01 | siła mutacji; dla sieci ~64 tys. wag 0.04 była za mocna |
| mutRate | 1 | część mutowanych wag; 0.05 w teście zepsuło populację |
| sigmaDecay | 0.997 | sigma nie spada poniżej 0.01 |
| staleBoost | 1.3 | zwiększenie mutacji po 20 generacjach bez poprawy, max 2x sigma |
| elite / parents / tournament / crossover | 0.1 / 0.25 / 4 / 0.3 | |
| stallDecisions | 150 | koniec, gdy bot tyle decyzji nie idzie dalej |
| decisionsPerTile | 8 | limit decyzji = długość poziomu x 8 (60 kafli = 480) |
| maxDecisions | 4000 | górny limit |
| stages / stageProgress | 60,120,200 / 0.9 | dłuższy poziom, gdy elita przechodzi 90% |
| workers | 5 | procesy gry |

### Punktacja (wzór ustala Igor)

`3000 x postęp + 1 x wynik z gry`. Pozostałe składniki to coin 0, winBonus 0, speedBonus 0 i deathPenalty 0. Wynik z gry to SCORE z HUD: moneta 10, blok z pytajnikiem 100, brick 20, powerup 250, jaskinia 500, wróg 100-1000 (`shared/game.json`).

### Sieć (64 502 wagi)

| warstwa | wartość |
|---|---|
| memory (dodatkowe wejścia) | 2: przyciski z poprzedniej decyzji, postęp, czas, teren 12 kafli do przodu, licznik stania |
| tileEmb / entEmb | 8 / 4 |
| enemyHidden | 16 |
| sploty | 16 / 32 / 32 (conv4 = 0) |
| gęste | 128 / 64 (dense3 = dense4 = 0) |

## Ustawienia przed zmianą (dla porównania)

Ewolucja: pop 500, levels 4, gens 500, sigma 0.04. Reszta jak wyżej.

Sieć (133 166 wag): memory 2, tileEmb 8, entEmb 4, enemyHidden 24, sploty 24 / 32 / 48, gęste 192 / 96 / 48.

## Testy (6 minut na wariant, 200 botów, 4 poziomy, walidacja na 20 stałych poziomach)

| wariant | wagi | walidacja: najlepszy postęp | najwięcej wygranych / 20 |
|---|---|---|---|
| średnia, memory 2, sigma 0.01 | 64 502 | **0.78** | **13** |
| mała, memory 0 (jak `first`), ziarno 7 | 10 982 | 0.72 | 12 |
| mała, memory 0, ziarno 8 | 10 982 | 0.76 | 11 |
| mała, memory 1 | ~11 tys. | 0.72 | 11 |
| mała, memory 2, ziarno 7 | 11 686 | 0.59 | 5 |
| mała, memory 2, ziarno 8 | 11 686 | 0.70 | 11 |
| duża (stara domyślna), sigma 0.04 | 133 166 | 0.43 | 0 |
| duża, mutRate 0.05 | 133 166 | 0.26 | 0 |

Każdy wariant był uruchomiony raz albo dwa razy, a różnice między średnią i małą siecią są niewielkie. Duża sieć była wyraźnie gorsza.

## Znalezione problemy i poprawki

1. **Maruderzy blokowali generację.** Typowy bot grał ~180 decyzji, ale poziom trwał do ~2300 rund, bo kilka botów pełzło do przodu. Dodany `decisionsPerTile` przyspieszył trening 3-6x.
2. **Duża sieć nie znosi mutacji.** Przy 133 tys. wag nawet sigma 0.0025 psuła 63% dzieci (mała sieć: 0%). Dlatego ustawiona jest sieć ~64 tys. i sigma 0.01.
3. **Losowe poziomy w każdej generacji dawały zaszumioną selekcję**, a mutacja rosła bez potrzeby. Dodany `levelHold` (5), `staleBoost` zmniejszony do 1.3, górny limit sigma 2x.
4. **Stare modele** (`first`, `second`, `third`) mają zapisane stare rozmiary sieci (`LEGACY_NETWORK` w `evo/config.py`), więc nadal działają.

## Co jeszcze można zrobić

1. Dłuższy trening tej konfiguracji (30-60 min). Testy trwały tylko 6 minut.
2. Więcej poziomów na ocenę (`levels` 6-8).
3. Kara za śmierć (`deathPenalty`) albo mniejsze `gameScore`. To decyzja co do wzoru punktacji.
4. Dodatkowa ocena elity na stałych poziomach.
5. Strategia ewolucyjna (ES / CMA-ES) albo uczenie przez wzmacnianie (PPO), przy których duże sieci zwykle uczą się lepiej niż przy algorytmie genetycznym.
