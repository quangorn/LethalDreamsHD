/* battle/occ.h — наблюдатель занятости клеток мобов (LDHOOK_MOB_OCC).
 *
 * env `LDHOOK_MOB_OCC=1` (или ведущий t/T) — разбор в mob_occ_init() при
 * initldhook. Дефолт выключен: наблюдатель не читает память игры и не печатает.
 * env `LDHOOK_MOB_OCC_EVERY=<K>` — период выборки на юнит, дефолт 10; K<=0 = 1.
 * Первый тик юнита выбирается всегда.
 *
 * Вызов — из H1 (battle_trace_tick_begin, battle/trace.cpp) на входе тика,
 * до сброса полей тика: code = код H3 (0x44cbc5) ПРЕДЫДУЩЕГО тика цикла.
 *
 * Одна строка на выбранный тик:
 *
 *   OCC tick=%ld unit=%d cx=%d cy=%d cz=%d px=%d py=%d pz=%d
 *           t0=%08x t1=%08x t2=%08x s1=%ld s2=%ld code=%d
 *
 *   cx,cy,cz — три dword по цепочке *(unit+0x138) (game_ctx) → +0xc (pos-тройка),
 *              тот же источник, что leaf 45c6f0 и capture v15 `ctx_pos`;
 *   px,py,pz — тройка движения unit+0x68..0x70 (int-биты);
 *   t0..t2   — float-биты цели unit+0xa4..0xac (m0..m2 в BATTLE);
 *   s1,s2    — размеры map1 ([ai+0x70]) и map2 ([ai+0x7c]), ai = unit+0x138;
 *   code     — код H3 текущего (предыдущего) тика; -1 если не записан.
 *
 * Все разыменования под __try; сбой чтения — вся строка sentinel'ами
 * (-1, t0..t2 = 0xFFFFFFFF). Наблюдатель только читает игровую память.
 */
#ifndef BATTLE_OCC_H
#define BATTLE_OCC_H

#include <windows.h>

#define MOB_OCC_ENV        "LDHOOK_MOB_OCC"
#define MOB_OCC_EVERY_ENV  "LDHOOK_MOB_OCC_EVERY"
#define MOB_OCC_SHARED_ENV "LDHOOK_OCC_SHARED"
#define MOB_OCC_PEN_ENV    "LDHOOK_OCC_PEN"

/* Эксперимент общей занятости (env `LDHOOK_OCC_SHARED=1|2|3`): реестр клеток
 * юнитов обновляется на H1 из game_ctx-тройки (та же клетка, что OCC), а
 * радиальный скан cb40 (`battle/path.cpp`) на клетку, занятую ДРУГИМ юнитом:
 *   1 — клетка не исследуется (путь огибает толпу);
 *   2 — исследуется с фиксированным штрафом `LDHOOK_OCC_PEN` к метрике;
 *   3 — исследуется со штрафом `pen × число чужих юнитов` в клетке: клетка
 *       допускает несколько юнитов, но свободная дешевле (учёт совместного
 *       стояния в pathfinding).
 * Дефолт выкл: ни записей, ни пропусков, ни штрафов. Реестр — 128 юнитов и
 * хэш клеток (без аллокаций); self = BattleAI (unit+0x138), lookup — O(1). */
int  occ_shared_on(void);        /* 0 выкл, 1 пропуск, 2 штраф, 3 штраф×count */
int  occ_shared_active(void);    /* 1 = эксперимент включён (H1 нужен) */
float occ_shared_pen(void);      /* величина штрафа (env LDHOOK_OCC_PEN) */
void occ_shared_note(void *self, int x, int y, long tick); /* текущая клетка (H1) */
int  occ_shared_foreign(void *self, int x, int y); /* чужих юнитов в клетке (0..N) */
int  occ_shared_other(void *self, int x, int y);   /* клетка занята другим self */
/* Сводка попаданий: queries — обращений cb40 к реестру, hits — из них занятых.
 * Нужна для проверки, что ключ клетки совпадает с пространством cb40. */
void occ_shared_stats(long *queries, long *hits, long *cells_used);
/* Дамп слота реестра (idx → x, y, last_tick, self); 0 — слот пуст. */
int  occ_shared_peek(int idx, int *x, int *y, int *last, void **self);

/* Разбор env при init; иначе наблюдатель полностью инертен. */
void mob_occ_init(void);
int  mob_occ_enabled(void);

/* Один выбранный тик юнита (unit_id — ordinal H1, > 0; tick — номер тика). */
void mob_occ_unit_tick(void *unit, int unit_id, long tick);

#endif /* BATTLE_OCC_H */
