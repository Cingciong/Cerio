# Trudność segmentów dla botów

2026-11-04 21:13. Każdy segment z `levels/normal/` zagrały osobno całe populacje modeli `es_300`, `es_big2`, `exp_med2`, `es_cur`, `es_speed` (1304 botów).

Trudność 0-1000 = 1000 x (1 - (część botów, które przeszły + średni postęp) / 2). 0 = przechodzą wszystkie, 1000 = nikt nie rusza ze startu.

| # | segment | trudność | przeszło botów | średni postęp | szerokość (kafle) | planer | tag |
|---|---|---|---|---|---|---|---|
| 1 | world32-1 | 252 | 71% | 79% | 37 | przechodzi |  |
| 2 | smb3_world23-2 | 387 | 41% | 81% | 35 | przechodzi |  |
| 3 | smb3_world25-1 | 522 | 39% | 57% | 39 | przechodzi |  |
| 4 | world11-2 | 544 | 23% | 68% | 56 | przechodzi |  |
| 5 | smb3_world21-1 | 557 | 26% | 63% | 50 | przechodzi |  |
| 6 | smb3_world23-1 | 573 | 17% | 69% | 58 | przechodzi |  |
| 7 | world31-1 | 576 | 28% | 57% | 60 | przechodzi |  |
| 8 | world13-4 | 663 | 19% | 48% | 50 | przechodzi |  |
| 9 | world11-3 | 696 | 9% | 51% | 48 | przechodzi |  |
| 10 | world32-3 | 696 | 5% | 56% | 45 | przechodzi |  |
| 11 | world11-1 | 704 | 18% | 41% | 28 | przechodzi |  |
| 12 | smb3_world23-4 | 706 | 15% | 43% | 17 | przechodzi |  |
| 13 | world32-5 | 715 | 11% | 46% | 48 | przechodzi |  |
| 14 | world11-5 | 717 | 5% | 51% | 60 | przechodzi |  |
| 15 | smb3_world25-2 | 766 | 10% | 37% | 38 | przechodzi |  |
| 16 | world32-2 | 774 | 8% | 38% | 48 | przechodzi |  |
| 17 | world33-3 | 774 | 7% | 38% | 60 | przechodzi |  |
| 18 | smb3_world14-2 | 778 | 2% | 42% | 37 | przechodzi |  |
| 19 | world21-1 | 785 | 5% | 38% | 53 | przechodzi |  |
| 20 | world13-3 | 793 | 2% | 39% | 56 | przechodzi |  |
| 21 | world33-2 | 815 | 3% | 34% | 55 | przechodzi |  |
| 22 | smb3_world14-1 | 816 | 1% | 36% | 48 | przechodzi |  |
| 23 | world31-2 | 818 | 1% | 35% | 58 | przechodzi |  |
| 24 | smb3_world21-3 | 819 | 0% | 36% | 48 | NIE (doszedł do 38%) | bot_nie_do_przejscia |
| 25 | world33-1 | 849 | 0% | 30% | 55 | przechodzi |  |
| 26 | world13-1 | 881 | 0% | 24% | 55 | przechodzi |  |
| 27 | world11-4 | 887 | 2% | 21% | 60 | przechodzi |  |
| 28 | world63-1 | 898 | 0% | 20% | 74 | NIE (doszedł do 73%) | bot_nie_do_przejscia |
| 29 | world33-4 | 899 | 0% | 20% | 60 | przechodzi |  |
| 30 | world21-3 | 907 | 0% | 18% | 55 | przechodzi | bot_trudny |
| 31 | world33-5 | 918 | 0% | 16% | 60 | przechodzi | bot_trudny |
| 32 | world13-2 | 922 | 0% | 16% | 53 | NIE (doszedł do 21%) | bot_nie_do_przejscia |
| 33 | smb3_world21-2 | 926 | 0% | 15% | 46 | NIE (doszedł do 39%) | bot_nie_do_przejscia |
| 34 | smb3_world23-3 | 935 | 0% | 12% | 36 | przechodzi | bot_trudny |
| 35 | world21-2 | 969 | 0% | 6% | 57 | przechodzi | bot_trudny |
| 36 | smb3_world25-3 | 970 | 0% | 6% | 50 | NIE (doszedł do 6%) | bot_nie_do_przejscia |
| 37 | world32-4 | 973 | 0% | 5% | 55 | NIE (doszedł do 5%) | bot_nie_do_przejscia |

Wartości są też w `bot-evo/segments.json` (segment -> trudność).

Planer = bot z przeszukiwaniem (bot-evo/planner.ts, jak zwycięzca Mario AI 2009), grany osobno na każdym segmencie, najpierw zwykłe, potem 2x dłuższe i 3x szersze wyszukiwanie (`bot-evo/levelcheck.ts`, wynik w `segments_planner.json`).
Oznaczenia są dopisane w plikach `levels/normal/*.json` w osobnym polu `botTags` (pole `tags` należy do generatora): `bot_nie_do_przejscia` = planer nie przeszedł; `bot_trudny` = trudność >= 900. Nie zmienia to niczego w grze. Segmenty `bot_nie_do_przejscia` są pomijane w poziomach treningowych i w nagraniach planera.
