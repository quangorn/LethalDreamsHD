# tools/ldhook — .pyd-хуки в памяти (PLAN_proxy_dll.md, §2A, Фазы 0-бис–5)

Механизм доставки кода без правки EXE: расширение Python 2.2.3 (`ldhook.pyd`)
грузится из патчимого игрового скрипта явным `imp.load_dynamic()`; `initldhook`
ставит три хука **в памяти** — скан сигнатур в `.text`, `VirtualProtect`, `E9 rel32`.
EXE на диске не меняется (md5-цепочка цела), правило «игра только для чтения»
соблюдено.

| сайт | VA (baseline) | логика | источник |
|---|---|---|---|
| site1 | `0x41ce31` | масштаб листов/advance 4x-шрифтов; guard `k==1` → identity | cave1 |
| site2 | `0x40b494` | нормировка шрифта сразу при SetFont (`FUN_0041cc90`) | cave2 |
| site3 | `0x47dd80` | `matrix[0] = matrix[5]*h/w` перед сеттером `FUN_0046f970`; guard `4*h==3*w` → identity | cave3 |
| site5 | `0x45e0a0` + `0x45e163` | диагностика поиска цели: логирование кандидатов, метрик, порогов (пролог + хвост цикла + эпилоги `ret 10h`) | `docs/PERF_BATTLE.md` |
| site6 | `0x45e0a0` | полный detour: faithful-цикл `FUN_0045e0a0` на C++ (`LDHOOK_SITE6=1`) | `docs/PLAN_BATTLE_AI_CPP.md` |

Guard'ы перенесены 1:1: 4:3 остаётся побитово прежним (никаких записей).
site3 считает FP-последовательность `cave3` (x87: `fild`/`fild`/`fdivp`/
`fmul m32`/`fstp m32`) в отдельном naked-хелпере `site3_fp` — результат
побитово совпадает с `exepatch12` (`matrix[0] = 0x3F7987FA`).

`.text` для скана берётся из PE-заголовков (VA + VirtualSize), не из констант:
под чужим EXE (`vendor/py223/PYTHON.EXE`) модуль грузится без риска выйти за
секцию, а сдвиг `.text` в игре не ломает установку хуков.

Канва: `docs/PLAN_proxy_dll.md` (§2A, §4 Фазы 1–3). Порт боевой логики и поиска
пути — `docs/PLAN_BATTLE_AI_CPP.md` (цель — читаемость, fidelity-first; нативные
листья для GUI/плумбинга допустимы). Правила: `AGENTS.md`.

## Файлы

| файл | роль |
|---|---|
| `ldhook.cpp` | .pyd: логгер + `install_site1/2/3/5/6` (скан + E9) + общие утилиты + Python-API отладки + `initldhook`. Порт на C++ (Вариант B: C++ + статический CRT `/MT`); `initldhook` — `extern "C"` (C-ABI для `imp.load_dynamic`). `ldhook.c` оставлен как reference (DEPRECATED, не собирается). |
| `ldhook_internal.h` | общие объявления между translation units: логгер/троттлинг/замер времени, `rel32_fits`, трамплины (`site*_hook`, `s5/s6_*_hook`) и счётчики сайтов; сигнатуры сайтов (только для установки). |
| `sites_hd.cpp` | site1/site2/site3: impl'ы, naked-трамплины, x87-хелпер `site3_fp` (перенесено из `ldhook.cpp`, логика 1:1). |
| `battle/structs.h` | именованные структуры `BattleAI`, `Candidate` (=`LDObject`), `TreeNode`, `GridLevel`, `GridCell`, `PathState`, `LDPos` с семантическими полями и layout-`static_assert`; размер `BattleAI` уточняется Фазой 1. |
| `battle/battle.h` | объявления слоёв боевого AI (grid/path/target/tick). |
| `battle/native.{h,cpp}` | `native::fn(VA)` = base + (VA−0x400000) + именованные обёртки листьев (`lower_bound` 0x434bc0, `tree_lookup` 0x449160, `register_occupied_slot` 0x45dd00). |
| `battle/path.cpp` | pathfinding: `s6_tree_next`, `s6_map_lower_bound`, `s6_pfs_ctor`, `s6_imax` (0x45c390), `s6_path_tree_search` (0x45c3a0), `s6_path_search`. |
| `battle/grid.cpp` | доступ к сетке: спуск по `next_level` (+0x1c), ячейка `cells + idx*0x34`. |
| `battle/target.cpp` | цикл поиска цели `FUN_0045e0a0` и callees (`ce80`/`c880`/`c5a0`/`c4b0`/`dd70`), хуки site5 (диагностика) и site6 (faithful-порт + счётчики цикла). |
| `battle/move.cpp` | `s6_unit_ai_tick` — тик юнит-AI `FUN_0045eee0` (Фаза 4: порт тела + детур). |
| `battle/tick.{cpp,h} + trace.h` | тик `FUN_0044bdd0` (Фаза 5) и trace-каркас `LDHOOK_BATTLE_TRACE` (формат строки — п. 1.7 плана; API/формат — `trace.h`). |
| `battle/trace.cpp` | наблюдатели тика H1/H2/H3/H7 + trace-строка (29 полей; H5/H6 — точки site5/порта), общий счётчик `vis` с портом `s6_ai_update`, пиннинг seed'а R1..R3. |
| `battle/capture.{cpp,h}` | офлайн-захват (`LDHOOK_BATTLE_CAPTURE=<jsonl>`): по-вызовные записи `cap`/`res`/`grid`/`eee0_*`/`bdd0_cap`/`bdd0_res`/`bdd0_in`/`bdd0_leaf`/`bdd0_leaf_pre`/`bdd0_leaf_post`/`bdd0_site_pf`/`bdd0_cand`/`bdd0_native`; хуки сайтов нативных вызовов тела `44bdd0` |
| `battle/native_sites.{cpp,h} + native_sites_table.inc` | таблица RECORD-сайтов не-листовых нативов `44bdd0` (эмитируется `tools/probes/gen_native_sites.py`) и стубы с записью аргументов/результата |
| `battle/leaf_sites.{cpp,h}` | хуки логических листьев `44bdd0` (`bdd0_leaf`): запись ecx, аргументов и возврата |
| `fetch_headers.py` | официальный Python 2.2.3 (python.org): `Include/*.h` + `PC/pyconfig.h` → `vendor/py223/include/` (untracked) |
| `build.py` | MSVC x86 (`/LD /MT /EHsc /O2 /W3 /fp:precise`) по списку источников → `build/ldhook/ldhook.pyd` (gitignored). `/fp:precise` обязателен — битовая identity 4:3 в site1/site3 |
| `smoke_api.py` | локальный смоук Python-API под `vendor/py223` (без игры): `log`/`set_level`/`stats`/`site6_stats`, уровень 0, TypeError, безопасный скан `.text` |
| `patch_ui.py` | каноническая установка загрузчика в игру: `--build` (ui.pyc + блок `imp.load_dynamic`), `--install` (бэкап + `.pyd` + `ui.pyc`), `--restore` |
| `check_sites.py` | аудит Фазы 4 (без игры): уникальность трёх сигнатур в `.text`, вердикт `installable`/`patched`/`UNEXPECTED` (rc 1) для установки и baseline |
| `report_sites.py` | отчёт «что загрузилось» по логу прогона: loader/`.text`, маркер, site1/2/3, site5/site6, env-гейты, `FIRED`; rc 0 = все нужные сайты на месте (`--contour install|baseline`) |
| `spike.py` | полная копия установки → `<scratch>/ldhook/tree`, ldhook.pyd в корень, `ui/ui.pyc` = `patches/ui/ui.py` + блок `imp.load_dynamic`, config для scratch; `--baseline` — EXE = baseline |
| `probe_spike.ps1` | спайк 0-бис: запуск из scratch, снимок ОКНА, гашение, проверка маркера |
| `probe_phase1.ps1` | Фаза 1: «Новая игра» → экран выбора персонажа (site1), снимок окна, печать `hdlog.txt` с «FIRED» |

## Логгер (Фаза 3)

Один лог движка — `hdlog.txt` в каталоге EXE: тот же файл, куда пишут игровые
Python-патчи (`hd_scale.py`, `tex_hook_*.py`), поэтому `probe_exitcode.ps1`
уже копирует его хвост в `<Tag>_hdlog.txt`. `ldhook_log.txt` прежних фаз
больше не пишется.

Формат строки: `ldhook: 12:34:56.789 t3b58 I ...` (время, tid, уровень
`I`/`D`), дубль — `OutputDebugStringA`.

| флаг | поведение |
|---|---|
| `LDHOOK_LOG=0` (`off`) | файл не создаётся, ODS молчит; маркер `ldhook_marker.txt` пишется только при уровне ≥ 1 |
| `LDHOOK_LOG=1` (дефолт) | диагностика: загрузка, установка сайтов, guard identity, первый вызов хука (`FIRED`); ЧИСЛОВАЯ трассировка сайтов не пишется |
| `LDHOOK_LOG=2` (`debug`) | + числовая трассировка: масштабирующий путь (троттлинг: site1 4+1024, site2 4+1024, site3 3+300), поиск цели (site5 — первые 4 вызова/итерации + каждый 8-й/256-й; site6 — pre-scan/map1/итерации первых 2 вызовов, сводка вызова, окно 5 с) |
| `LDHOOK_BATTLE_TRACE=1` | трассировка боевого тика (`battle/trace.cpp`, формат — `battle/trace.h`): одна строка `BATTLE …` на вызов `FUN_0044bdd0` (несёт `us` — весь тик, `e0n`/`e0us` — вызовы и µs `e0a0`); хуки H1/H2/H3/H7 ставятся только при включённом флаге (H5/H6 читаются из трамплинов site5 либо из порта site6) |
| `LDHOOK_BATTLE_TRACE=2` | то же + `TICKSEC` раз в секунду (`n/us_sum/us_max/e0_sum/e0_max/over10/over20/over50/code1/code3`) и полная `BATTLE` только для тиков >5 ms — для длинного ручного боя (`tools/probes/play_profiled.ps1`, разбор `tick_stats.py`) |
| `LDHOOK_E0_DIAG=1` | диагностика faithful-цикла портованного `FUN_0045e0a0` (`LDHOOK_SITE6=1`): сводка визитов кандидатов на вызовы с `iters > 100` — формат и кап см. «site6»; плюс разложение µs path-слоя и итог тика (`E0PATH`/`E0PATHSUM`/`E0TICK`, см. выше); дефолт выкл, поведение побайтно прежнее |
| `LDHOOK_SEED=<uint32>` | пиннинг RNG для A/B: `push <константа>` на R1..R3 (`0x49ebcf`, `0x4a7677`, `0x4ae87f`) + `whrandom.seed(7,11,13)` из загрузчика `.pyd`; decimal или `0x`-hex. Не задан — seed-хуки не ставятся |
| `LDHOOK_MOB_OCC=1` | наблюдатель занятости клеток мобами (`battle/occ.cpp`): строка `OCC tick unit cx cy cz px py pz t0 t1 t2 s1 s2 code` на выборку тика юнита (K задаёт `LDHOOK_MOB_OCC_EVERY`, дефолт 10); `cx,cy` — клетка pos-тройки game_ctx (`unit+0x138 → +0xc`); дефолт выкл, ни чтений, ни строк. Разбор — `tools/probes/occ_analyze.py` |
| `LDHOOK_OCC_SHARED=1\|2\|3` | эксперимент общей занятости (`battle/occ.cpp`, `battle/path.cpp`; без `LDHOOK_MOB_OCC`): реестр 128 юнитов обновляется на H1 из game_ctx-клетки, хэш клеток даёт O(1)-lookup; радиальный скан `cb40` на клетку других юнитов — режим 1 пропускает её, режим 2 штрафует фиксированно, режим 3 — штраф × число чужих (клетка допускает нескольких, свободная дешевле); дефолт выкл, ветвь скана дословно прежняя |
| `LDHOOK_OCC_PEN=<float>` | величина штрафа режимов 2/3 (метрика клетки с чужими юнитами), дефолт 10.0 |
| `LDHOOK_MELEE_MUL=<f>` | detour `SetAttackRanges` (0x4477b0): оба поля `unit+0xfc/+0x100` (квадраты дистанций) умножаются на `f`, радиус растёт в `f` раз; дефолт — ключа нет, хук не ставится |
| `ldhook.cfg` | файл профиля рядом с `.pyd` (`KEY=VALUE`, `#` — комментарий): те же ключи без env; приоритет env > файл > дефолт. Ставит/снимает `patch_ui.py --install/--restore` из `tools/ldhook/ldhook.cfg` |

`ldhook.set_level(n)` из игрового скрипта перекрывает env на лету (возвращает
прежний уровень); `ldhook.log(msg)` — строка info из Python; `ldhook.stats()`
→ `(site1, site2, site3, level, fc_calls, fc_iters, fc_code1, fc_code3,
fc_code4, fc_rot, fc_us_sum, fc_us_max)` — счётчики faithful-цикла `e0a0`
(коды 1/3/4; `code=0` пустой скан = `fc_calls − fc_code1 − fc_code3 − fc_code4`).
Ротация: файл > 64 MiB → `hdlog.txt.1` (`LDHOOK_LOG_MAX` в `ldhook_internal.h`).

В 4:3 при дефолтном уровне в лог попадают только диагностические строки:
`site3_impl: guard 4h==3w -> identity`, `site1_impl: k==1.0 -> identity (4:3)`
— трассировка уровня 2 относится к 16:9-ветке.

## Прогон

```
python3 tools/ldhook/fetch_headers.py
python3 tools/ldhook/build.py
PYTHONDONTWRITEBYTECODE=1 LDHOOK_LOG=2 vendor/py223/python.exe \
    tools/ldhook/smoke_api.py build/ldhook/ldhook.pyd   # API без игры
python3 tools/ldhook/spike.py --baseline           # scratch с baseline EXE (cave нет)
```

Дальше — канонический зонд `tools/probes/probe_exitcode.ps1` (новая игра →
оверленд, там работают site2 и site3); `LDHOOK_LOG` пробрасывается в игру
через окружение:

```
$env:LD_GAME="<scratch>/ldhook/tree"; $env:LD_SCRATCH="<scratch>"; $env:LD_REPO="<repo>"
$env:LDHOOK_LOG="1"      # или 2 для трассировки
powershell -NoProfile -ExecutionPolicy Bypass -File tools/probes/probe_exitcode.ps1 `
  3840 2160 1 ldhook_p3 -Sub ldhook_p3
```

4:3 identity (site3 guard + site1 identity) — тот же зонд с `1440 1080 1`;
`LD_REPO` лучше указать в scratch, чтобы не переписывать `hd.cfg` репозитория
(после 4:3 вернуть `hd.cfg` = `3840 2160 32 1`).

`spike.py` без `--baseline` — EXE = установленный (cave): сигнатуры сайтов уже
`E9 rel32`, хуки не встают (лог `signature NOT found`, это нормально). Такой
scratch удобен как эталон `exepatch12` для A/B при том же сейве/камере.

## Гейт (Фазы 1–3)

- `<scratch>/ldhook_p3/<tag>_hdlog.txt` (копия `hdlog.txt`) содержит
  `install_site1/2/3: ... found` и `site1_impl/site2_impl/site3_impl: first
  call (hook FIRED)`;
- 16:9 (`hd.cfg` = `3840 2160 32 1`): `site3_impl: ... matrix[0] 1.29904
  (0x3FA646F1) -> 0.974731 (0x3F7987FA) m5=1.73205 (0x3FDDB3ED)` — новые биты
  совпадают с эталоном `exepatch12`; `site1_impl: k=0.750347 -> scale path,
  keff=0.187587`;
- 4:3 (`hd.cfg` = `1440 1080 32 1`): `site3_impl: ... guard 4h==3w -> identity`,
  `site1_impl: k==1.0 -> identity (4:3)` — ни одной записи; site2 при этом
  срабатывает и зовёт `FUN_0041cc90` (в логе виден `site1_impl`);
- при `LDHOOK_LOG=1` строки только `I`; при `LDHOOK_LOG=2` появляется
  `D`-трассировка site3/site2/site1, троттлинг виден по номерам вызовов;
- формальный гейт — `python3 tools/ldhook/report_sites.py "<tree>/hdlog.txt"
  --contour baseline` (rc 0; разбирает последний прогон: loader/`.text`, маркер,
  site1/2/3, site5/site6, env-гейты, `FIRED`; `--contour install` — для cave-EXE);
- маркер `ldhook_marker.txt` пишется при уровне ≥ 1; при `LDHOOK_LOG=0` ни лога,
  ни маркера (проверяет `smoke_api.py` в обоих режимах);
- игра доходит до оверленда без крашей; снимок окна не чёрный (средняя
  яркость 4:3 0.271 / 4K 0.268 на `*_overland.png`);
- A/B с установленным cave-EXE на том же сейве/камере: кольцо домена
  `measure_disc` даёт hook **486x451** против cave **485x453**, центр совпадает
  (`2780,1309`) — геометрия идентична. Базовые замеры `a169d` = **1.4035** и
  `p12b` = **1.0531** воспроизводятся `measure_disc.ps1` на регионе
  `1540 1040 700 540`.

## Дальше (Фаза 4, PLAN_proxy_dll.md §4)

Фаза 4 выполнена (18.11.2026): **EXE не трогаем**, установка остаётся на
cave `exepatch12` (`171319bb…`), `ldhook.pyd` в поставку не входит — это
проверенный путь следующих правок движка. Аудит сайтов без игры:

```
python3 tools/ldhook/check_sites.py                      # установка + baseline
python3 tools/ldhook/check_sites.py --exe <путь к EXE>   # произвольный файл
```

Вердикты: `installable` (все 3 сигнатуры по одному разу в `.text` — baseline
`45e93d46…`, хуки встанут), `patched` (сигнатур нет, на сайтах `E9` — cave
`exepatch12`, `.pyd` штатно no-op), `UNEXPECTED` (rc 1 — сайты сдвинулись или
сигнатуры перестали быть уникальными; правку EXE пересмотреть, fallback А1).
Правило: **после любой правки EXE — `check_sites.py`**.

Живая матрица стабильности (Фаза 4): 4:3 `1920x1440`, `1440x1080`, `2880x2160`
— identity-guard'ы, записей нет; 16:9 `3840x2160` (повтор) — те же VA
`0x41ce31/0x40b494/0x47dd80` и те же биты `0x3FA646F1 -> 0x3F7987FA`, что и в
Фазах 2–3, крашей нет. Условия перехода на `.pyd` в установке (baseline EXE,
allowlist, `ui/ui.pyc`, исключение runtime-логов, гейт) — `docs/PLAN_proxy_dll.md`
§4 Фаза 4.

## Боевой поиск цели: диагностика (site5) и faithful-порт (site6)

**site5** (диагностика, активен при `LDHOOK_SITE6=0`) — логирует аргументы,
кандидатов, метрику `[obj+0x24]`, порог расстояния `[this+0x34]`, трекинг
`[this+0x30]`. Сайты: пролог `0x45e0a0` (7 Б), хвост цикла `0x45e163` (6 Б) и
эпилоги `add esp,0x34; ret 10h`. Уровни: `LDHOOK_LOG=1` — только «first call»;
`LDHOOK_LOG=2` — первые 4 итерации + каждый 256-й.

**site6** (`LDHOOK_SITE6=1`) — полный detour `FUN_0045e0a0`: faithful-цикл на
C++ (`battle/target.cpp`), callees портированы. Счётчики цикла отдаёт
`ldhook.stats()` (см. «Логгер»).

**`LDHOOK_E0_DIAG=1`** (только вместе с `LDHOOK_SITE6=1`) — диагностика faithful-
цикла: на каждом кандидате, ДО `s6_ai_update` и ДО разметки `filter=3`, снимается
`[cand+0x08]`/`[cand+0x24]`; визиты складываются в фиксированную стек-таблицу
(open-addressing, 1024 слота, без аллокаций). Вызов с `iters > 100` печатает одну
строку в `ld_info`: `E0DIAG call=… iters=… distinct=… rep=… null_returns=… code=…
map1=A->B f3=… f1=… mchg=… msame=… ovf=… reg=…` (f3 — скан выбрал уже помеченного;
mchg/msame — метрика того же кандидата при повторе изменилась/нет; ovf — визиты,
не учтённые таблицей; reg — дельта `register_occupied_slot` за вызов), плюс top-3
повторяющихся кандидатов `E0DIAG  rep=k cand=… visits=… metric A->B filter A->B`.
Кап 120 строк на прогон, затем `E0DIAG … capped`. Дефолт (флаг не задан) — ветки
диагностики не выполняются, поведение побайтно прежнее.

**E0PATH / E0PATHSUM / E0TICK** (тот же флаг, план 9.2a) — разложение µs path-слоя
`FUN_0045cb40`: `E0PATH` на том же гейте, что `E0COST` (`iters > 100`); доли
`lb_us`/`grid_us`/`ts_us` дизъюнктны и ⊆ `us_path` (lower_bound, `0x4570d0`, `0x45c3a0`
зовутся из grid-цикла по одному разу), «прочее» = цикл радиального окна и гейты;
`dup_call`/`dup_tick` — повторы ключа (клетка, цель) в вызове и в тике (фиксированная
таблица 4096 слотов, сброс на входе тика), `depthmax` — вложенность `0x45c3a0`.
`E0PATHSUM` — итоги по всем вызовам (период как у `E0COSTSUM`); `E0TICK` — итог тика
по вызовам `e0a0` (`calls/us/max_us/cap_hits/path_us/lb_us`) на выходе тика (H2).
Кап строк `E0PATH`+`E0COST` общий (400), `E0TICK` — 6000. Флаг не задан → ни записей,
ни строк, поведение побайтно прежнее. Разбор: `tools/ldhook/e0diag_report.py`,
`tools/probes/battle_ab_runs.py`.

**Два гейта.** `LDHOOK_SITE6` — мастер порта `e0a0` (site6/site5, диспетчер
`e0a0`, trace H5/H6), **дефолт 1** (поставка; `=0` — нативный путь).
`LDHOOK_SITE6_EEE0` — отдельный гейт detour'а `45eee0` (`install_tick_hook`),
**дефолт 0**: порт `e0a0` при нативном тике — конфигурация приёмки 9.1b/9.1c/9.1d;
`=1` включает и порт тика. Решения не пересозависимы:
`LDHOOK_SITE6_EEE0` влияет только на установку tick-хука и на выбор
порт/натив для `45eee0` (tick.cpp R17); решение по `e0a0` — только по
`LDHOOK_SITE6`.

```
LDHOOK_LOG=2 <EXE>                 # диагностика поиска цели
python3 tools/ldhook/patch_ui.py --build     # ui.pyc + загрузчик (.pyd)
python3 tools/ldhook/patch_ui.py --install   # бэкап + .pyd + ui.pyc в установку
python3 tools/ldhook/patch_ui.py --restore   # откат: вернуть ui.pyc, снять .pyd
```

История: cap итераций (`site4`, 19.11.2026) лаги убирал, но ломал агро (31%
поисков → «цель не найдена»); код и API сняты в п. 3.4 плана. Разбор —
`docs/PERF_BATTLE.md`, «Кап итераций (19.11.2026 — снято)».

## Офлайн replay-харнесс e0a0 (LDHOOK_BATTLE_CAPTURE)

Опционально; без `LDHOOK_BATTLE_CAPTURE` файл не пишется, хуки листьев не
ставятся. Хуки — на входе cb40/c690/c5a0 (`E9`, 5 Б), поток листьев пишется в
`res`. Прогон в scratch-дереве (`$env:LD_GAME`), не в установке:

```
python3 tools/ldhook/build.py
python3 tools/probes/battle_replay_build.py
build/ldhook/battle_replay.exe [--chained] [--leaf-replay|--real-path] <capture.jsonl> <res_port.jsonl>
python3 tools/probes/battle_replay_diff.py <capture.jsonl> <res_port.jsonl> [--prefix=N] [--fields=a,b,…] [--limit=N]
python3 tools/probes/leaf_stream_diff.py <capture.jsonl> <res_port.jsonl> [--extra-limit=N]
```

`battle_replay_diff.py` — сравнение по seq (node, code, iters, iter_seq,
`map1_after`, `occ_after`, leaf; `--fields=leaf` — только поток листьев); rc 0 равно,
1 расхождение, 2 битый вход, 3 prefix не выполнен; `DIVERGE` + ±2 контекста в stdout.
`leaf_stream_diff.py` — поэлементное сравнение `res.leaf.path` с
`res_port.leaf.path` по seq (общий префикс + маркер `EXTRA` хвоста); rc 0/1/2.

Версии захвата по родам записей: `CAP_VERSION 10` (`cap`/`res`/`grid`/`eee0_*`),
`CAP_BDD0_VER 11` (пара `bdd0_cap`/`bdd0_res`), v12 (`bdd0_in`, `bdd0_leaf`), v15
(`bdd0_in."ctx_pos"` — независимая тройка `[*(unit+0x138)+0xc]`; старые файлы
читаются прежним путём, 45c6f0 остаётся SKIP-тавтологией), v16 (аддитивно:
`bdd0_in."band_pos"` — `ok/x/y/sa/sl/sm` на элемент ленты; `grid`-запись из bdd0-пути;
`bdd0_leaf_pre`/`bdd0_leaf_post` только для листа `0x45e1d0` — блобы `pf`/`rec`/`sub`/`ctx`/`bandrec`
и `maps` обеих RB-карт), v17 (аддитивно: 20 внутренних сайтов листа `0x45e1d0` — номера 35..54,
`battle/leaf_sites.cpp`) в тот же поток `bdd0_leaf` и `bdd0_site_pf` на сайте `0x45e320` — блоб
pre/post после `45c8c0`; ABI-гейт сайтов допускает caller-clean cdecl только для `0x4cfa11` с байтами
`83 C4 04` в continuation), v18 (аддитивно: вид листа `LS_K_INT_W2_ARG1` — пара float `456b20` по out-arg1
в `w[0..1]` на сайтах `0x45e297/0x45e2ab/0x45e49b/0x45e4b1`, и `kind:"bdd0_cand"` — PathState 0x58 на выходе
`45ce80` у сайтов `0x45e443/0x45e487`; `battle/leaf_sites.*`, `battle/capture.cpp`). Ключи по версиям: v3 — `ai_words` (скалярный блок
BattleAI), v4 — `ai_words_after`; v5 — запись `grid` перед первой `cap` (уровни/размеры,
`cells` (LDPos-вид, метрики, ключи, связи), `rows`, статусы world-дерева, внешние входы
эвристики, `res.timer`); v6 — значения гейта листьев + стек-арги cb40; v7 — `scale`/`scale_ok`:
float `world[0x120]` на входе каждого cb40-вызова по цепочке self→[0]→+4→+0x120, харнесс
подаёт его world-масштабу перед каждым cb40-вызовом порта; v8 — снимок цепочки c3a0 на каждый
cb40-вызов (count, idx, min/max, key, next, chain, status), replay применяет снимок,
собственные регистрации порта питают `tree_lookup`. Порт исполняет
`s6_path_search`/`s6_pfs_ctor`/`s6_tree_next`/`s6_heuristic` сам; `res_port.leaf` — его
поток листьев. Отсутствие ключей в захвате — сводки `GATE:`/`SCALE:`/`CHAINSTATE:`,
счётные значения годны только при skipped = 0.

Гейт (решение 3.7) — режим по умолчанию (real pathfinding): replay сам сравнивает результат
и leaf-поток (`LEAF:`/`RESULT:`, rc 1 на расхождении), полевой уровень —
`battle_replay_diff.py`. `--leaf-replay` — A/B харнесса с подменой листьев, **без сравнения**
(блок сравнения в `if (!leaf_replay)`), его rc 0 вакуумный, не гейт. Захваты без
используемого `grid` ⇒ `ERROR`, rc 2. Живой A/B — санитарный:
`trace_diff.py --align=ordinal`; `unit=` в trace синтетический, кросс-прогонная сверка
сравнивает разные юниты.

`--chained` — **диагностика, не гейт**: игра очищает карты кандидатов/занятых
**между** вызовами e0a0 — `FUN_0045ca70` на `0x45efd7` перед регистрацией seed,
условно по биту 7 флагов `[obj]` (в захвате `cap.map1` следующего вызова = 1
узел против сотен в `map1_after`), поэтому `entry_state_mismatch` в цепи ожидаем
и не дефект порта; faithful-гейт — обычный per-call replay (`battle_replay_diff.py`).
Реплика инициализируется один раз из первой полной `cap`, дальше в каждый вызов подаётся
СОБСТВЕННОЕ after-state порта; после каждого схода сравниваются `node/code/iters/iter_seq`
и after-state (`map1_after`/`occ_after`/`ai_words_after`). Класс `MUTATE` = результат совпал,
а состояние нет; в выводе — дельта (pos/pos_addr/filter/g/cost) и ветка порта
(`dd70` branch 1 → `0x45dd00`). Итог `CHAIN:` даёт chain_length, survived (= число совпавших
подряд вызовов до первого расхождения), entry_state_mismatch, first_div_seq/class,
ai_after_compared/ai_after_skipped/ai_words_mismatch; rc 0 равно, 1 расхождение, 2 битый вход.
Скалярный блок сравнивается только при наличии ключа (с v3/v4), отсутствие — сказано в
строке `CHAIN`. `LD_REPLAY_TRACE=1/2` — лог порта в stderr.

## Офлайн-харнесс тика `44bdd0` (bdd0_harness)

Захват по вызовам тела `44bdd0` (env `LDHOOK_BATTLE_CAPTURE=<jsonl>`, прогон в scratch-дереве,
не в установке): пара `bdd0_cap` (H1 `0x44bdf5`, ECX = unit) / `bdd0_res` (H2 `0x44d074`),
снимок входа `bdd0_in`, поток логических листьев `bdd0_leaf`, поток не-листовых нативов
`bdd0_native` (с `ww` — post-state BattleAI+0x00..0x38 от `45eee0`). Драйвер подставляет
записанные значения и исполняет порт тика.

```
python3 tools/probes/gen_native_sites.py [--check|--report]   # таблица сайтов -> battle/native_sites_table.inc
python3 tools/probes/verify_native_sites.py                    # сверка байтов сайтов в EXE
python3 tools/probes/bdd0_harness_build.py
build/ldhook/bdd0_harness.exe <capture.jsonl> --impl port|native [--check NAME] [--no-check NAME]
    [--from-seq N] [--limit N] [--path-diff [--path-diff-json f]] [--json out] [--budget-ms N] [--budget-calls N]
python3 tools/probes/bdd0_corpus_run.py      # корпус (positive + corrupt_*), ожидаемые rc
python3 tools/probes/leaf_sites_selftest_build.py  # self-test эмиттера стубов
python3 tools/probes/bdd0_ab_diff.py <captureA.jsonl> <captureB.jsonl>     # живой A/B (санитарный)
```

Проверки (`tools/probes/bdd0/checks_builtin.cpp`): `res_match` (al/out/u170 против `bdd0_res`),
`state_match` (m0..m2), `native_args`/`native_seq`, `leaf_seq`/`leaf_args`, `handles`, `no_trap`,
`bounds`; SKIP-классы: uninit-аргументы, noncomparable by-value (`446a80`), unbound-указатели,
оборванный хвост захвата (`incomplete_tail`). rc 0 — FAIL нет.
Гейт Фазы 5 (решения 5.1c/5.1d) — `--impl port` rc 0 на реальном захвате; живой A/B — санитарный.
Синтез корпусных записей — `tools/probes/bdd0_synth.cpp`; модель нативов и арена — `tools/probes/bdd0/`.
