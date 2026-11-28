/* battle/occ.cpp — наблюдатель занятости клеток мобов (LDHOOK_MOB_OCC).
 * Формат строки, семантика полей и sentinel'ы — battle/occ.h.
 *
 * Гейт разбирается в mob_occ_init() (initldhook); выключенный флаг — единственный
 * branch в mob_occ_enabled(), ни чтений игровой памяти, ни строк лога.
 * Все разыменования — под __try/__except (идиома battle/trace.cpp): при сбое
 * поля строки становятся sentinel'ами, игра не тронута.
 * Счётчик выборки — фиксированная таблица 128 слотов (линейный поиск по
 * указателю юнита, без аллокаций); счётчик сбрасывается только на переполнение
 * таблицы — юнит выпадает из выборки, остальные продолжают.
 */
#include <windows.h>
#include <stdlib.h>
#include <string.h>

#include "../ldhook_internal.h"
#include "occ.h"
#include "trace.h"

#define OCC_UNIT_OFF_AI      0x138   /* unit → BattleAI (= game_ctx) */
#define OCC_UNIT_OFF_MOVE    0x68    /* unit → тройка движения (+0x68..+0x70) */
#define OCC_UNIT_OFF_TARGET  0xa4    /* unit → тройка цели (+0xa4..+0xac) */
#define OCC_CTX_OFF_TRI      0x0c    /* game_ctx+0xc → указатель на тройку */
#define OCC_AI_OFF_S1        0x70    /* BattleAI → размер map1 */
#define OCC_AI_OFF_S2        0x7c    /* BattleAI → размер map2 */
#define OCC_AI_OFF_SELFPOS   0x28    /* BattleAI → LDPos* юнита (pos поиска пути, B7) */
#define OCC_POS_OFF_X        0x0c    /* LDPos → x (int, клетка сетки) */
#define OCC_POS_OFF_Y        0x10    /* LDPos → y */

#define OCC_UNITS            128     /* слотов таблицы счётчиков */
#define OCC_EVERY_DEF        10      /* K по умолчанию: каждый 10-й тик юнита */

#define OCC_SHARED_MAX       128     /* слотов реестра общей занятости */
#define OCC_SHARE_PER_CELL   16      /* юнитов, запоминаемых на клетку */
#define OCC_CELL_BUCKETS     1024    /* хэш клеток (степень двойки) */
#define OCC_STALE_TICKS      1200    /* юнит без тика дольше — выпадает из реестра */

typedef struct {
    void *unit;                      /* NULL = слот пуст */
    long  n;                         /* тиков юнита с момента появления */
} occ_slot;

typedef struct {
    void *self;                      /* BattleAI (unit+0x138); NULL = слот пуст */
    int   x;                         /* текущая клетка юнита (game_ctx pos) */
    int   y;
    long  last;                      /* последний глобальный тик H1 (для expiry) */
} occ_shared_slot;

typedef struct {
    int   used;                      /* 0 = bucket пуст */
    int   x, y;                      /* ключ клетки */
    int   count;                     /* юнитов в клетке (может > OCC_SHARE_PER_CELL) */
    void *self[OCC_SHARE_PER_CELL];  /* владельцы (хвост при переполнении не пишется) */
} occ_cell_slot;

static int      g_on = 0;            /* 1 = наблюдение включено */
static long     g_every = OCC_EVERY_DEF;
static occ_slot g_tbl[OCC_UNITS];
static int      g_shared_on = 0;     /* 0 выкл, 1 пропуск, 2 фикс. штраф, 3 штраф×count */
static float    g_shared_pen = 10.0f;
static occ_shared_slot g_shared[OCC_SHARED_MAX];
static occ_cell_slot   g_cells[OCC_CELL_BUCKETS];
static int      g_cells_dirty = 0;   /* реестр изменился — перестроить хэш клеток */
static long     g_shared_tick = 0;   /* последний увиденный тик H1 */
static volatile LONG g_occ_queries = 0;  /* обращений cb40 к реестру */
static volatile LONG g_occ_hits = 0;     /* из них клетка занята чужим юнитом */

/* флаг ключа: env или `ldhook.cfg`; непустое числовое значение != 0 либо
 * ведущий `t`/`T` (atoi("true") == 0). */
static int occ_env_flag(const char *name)
{
    const char *s = ld_cfg_get(name);

    if (s == NULL || *s == '\0') {
        return 0;
    }
    if (*s == 't' || *s == 'T') {
        return 1;
    }
    return (atoi(s) != 0);
}

void mob_occ_init(void)
{
    const char *s;
    long k;

    g_on = 0;
    g_every = OCC_EVERY_DEF;
    memset(g_tbl, 0, sizeof(g_tbl));
    g_shared_on = 0;
    g_shared_pen = 10.0f;
    memset(g_shared, 0, sizeof(g_shared));
    memset(g_cells, 0, sizeof(g_cells));
    g_cells_dirty = 0;

    if (occ_env_flag(MOB_OCC_ENV)) {
        s = ld_cfg_get(MOB_OCC_EVERY_ENV);
        if (s != NULL && *s != '\0') {
            k = strtol(s, NULL, 10);
            g_every = (k > 0) ? k : 1;   /* K <= 0 эквивалентно 1 */
        }
        g_on = 1;
        ld_info("mob_occ: %s=1 every=%ld (строка OCC на выборке тиков юнита)",
                MOB_OCC_ENV, g_every);
    }

    /* Реестр общей занятости независим от OCC-строки: H1 ставится и при
     * выключенном LDHOOK_MOB_OCC (см. install_trace_sites). */
    s = ld_cfg_get(MOB_OCC_SHARED_ENV);
    if (s != NULL && *s != '\0') {
        long m = strtol(s, NULL, 10);
        if (*s == 't' || *s == 'T') {
            m = 1;                       /* ведущий t/T = пропуск */
        }
        if (m == 1 || m == 2 || m == 3) {
            g_shared_on = (int)m;
            s = ld_cfg_get(MOB_OCC_PEN_ENV);
            if (s != NULL && *s != '\0') {
                g_shared_pen = (float)atof(s);
            }
            ld_info("mob_occ: %s=%d pen=%g (%s)", MOB_OCC_SHARED_ENV, g_shared_on,
                    g_shared_pen,
                    g_shared_on == 1 ? "радиальный скан cb40 пропускает клетки других юнитов"
                    : g_shared_on == 2 ? "радиальный скан cb40 штрафует клетки других юнитов"
                                       : "радиальный скан cb40 штрафует по числу чужих юнитов в клетке");
        } else {
            ld_info("mob_occ: %s=%ld недопустим (1|2|3)", MOB_OCC_SHARED_ENV, m);
        }
    }
}

int mob_occ_enabled(void)
{
    return g_on;
}

int occ_shared_on(void)
{
    return g_shared_on;
}

int occ_shared_active(void)
{
    return (g_on != 0 || g_shared_on != 0) ? 1 : 0;
}

float occ_shared_pen(void)
{
    return g_shared_pen;
}

/* Клетка юнита (H1, game_ctx pos-тройка): линейный поиск по self (≤128 юнитов,
 * один раз на тик юнита) и пометка перестроения хэша клеток. */
void occ_shared_note(void *self, int x, int y, long tick)
{
    int i;

    if (self == NULL) {
        return;
    }
    if (tick > g_shared_tick) {
        g_shared_tick = tick;
    }
    for (i = 0; i < OCC_SHARED_MAX; i++) {
        if (g_shared[i].self == self) {
            if (g_shared[i].x != x || g_shared[i].y != y) {
                g_shared[i].x = x;
                g_shared[i].y = y;
                g_cells_dirty = 1;
            }
            g_shared[i].last = tick;
            return;
        }
        if (g_shared[i].self == NULL) {
            g_shared[i].self = self;
            g_shared[i].x = x;
            g_shared[i].y = y;
            g_shared[i].last = tick;
            g_cells_dirty = 1;
            return;
        }
    }
}

static unsigned occ_cell_hash(int x, int y)
{
    return ((unsigned)x * 73856093u ^ (unsigned)y * 19349663u) &
           (unsigned)(OCC_CELL_BUCKETS - 1);
}

static occ_cell_slot *occ_cell_find(int x, int y, int create)
{
    unsigned h = occ_cell_hash(x, y);
    int i;

    for (i = 0; i < OCC_CELL_BUCKETS; i++) {
        occ_cell_slot *c = &g_cells[(h + i) & (unsigned)(OCC_CELL_BUCKETS - 1)];

        if (!c->used) {
            if (!create) {
                return NULL;
            }
            c->used = 1;
            c->x = x;
            c->y = y;
            c->count = 0;
            memset(c->self, 0, sizeof(c->self));
            return c;
        }
        if (c->x == x && c->y == y) {
            return c;
        }
    }
    return NULL;                 /* хэш переполнен (128 юнитов < 1024 bucket'ов) */
}

static void occ_cells_rebuild(void)
{
    int i;

    memset(g_cells, 0, sizeof(g_cells));
    for (i = 0; i < OCC_SHARED_MAX; i++) {
        occ_cell_slot *c;
        void *self = g_shared[i].self;

        if (self == NULL) {
            continue;
        }
        if (g_shared[i].last != 0 &&
            g_shared[i].last < g_shared_tick - OCC_STALE_TICKS) {
            g_shared[i].self = NULL;     /* юнит не тикал дольше окна — освободить */
            continue;
        }
        c = occ_cell_find(g_shared[i].x, g_shared[i].y, 1);
        if (c == NULL) {
            continue;
        }
        if (c->count < OCC_SHARE_PER_CELL) {
            c->self[c->count] = self;
        }
        c->count++;
    }
    g_cells_dirty = 0;
}

/* Число ДРУГИХ юнитов в клетке (0 — клетка свободна для self). Хэш строится
 * лениво: один проход по ≤128 юнитам на изменение реестра, не на клетку скана. */
int occ_shared_foreign(void *self, int x, int y)
{
    occ_cell_slot *c;
    int i, n;

    if (g_cells_dirty) {
        occ_cells_rebuild();
    }
    c = occ_cell_find(x, y, 0);
    InterlockedIncrement(&g_occ_queries);
    if (c == NULL || c->count == 0) {
        return 0;
    }
    n = c->count;
    for (i = 0; i < OCC_SHARE_PER_CELL && i < c->count; i++) {
        if (c->self[i] == self) {
            n--;
            break;
        }
    }
    if (n > 0) {
        InterlockedIncrement(&g_occ_hits);
    }
    return n;
}

/* Сводка попаданий реестра: печатается по запросу (throttle — снаружи).
 * Нужна, чтобы отличать «рычаг не срабатывал» от «срабатывал без эффекта». */
void occ_shared_stats(long *queries, long *hits, long *cells_used)
{
    int i;
    long used = 0;

    if (queries != NULL) {
        *queries = (long)g_occ_queries;
    }
    if (hits != NULL) {
        *hits = (long)g_occ_hits;
    }
    for (i = 0; i < OCC_CELL_BUCKETS; i++) {
        if (g_cells[i].used) {
            used++;
        }
    }
    if (cells_used != NULL) {
        *cells_used = used;
    }
}

/* Дамп первых слотов реестра (для сверки пространства ключей с cb40). */
int occ_shared_peek(int idx, int *x, int *y, int *count, void **self)
{
    if (idx < 0 || idx >= OCC_SHARED_MAX || g_shared[idx].self == NULL) {
        return 0;
    }
    if (x != NULL) {
        *x = g_shared[idx].x;
    }
    if (y != NULL) {
        *y = g_shared[idx].y;
    }
    if (count != NULL) {
        *count = (int)g_shared[idx].last;
    }
    if (self != NULL) {
        *self = g_shared[idx].self;
    }
    return 1;
}

int occ_shared_other(void *self, int x, int y)
{
    return occ_shared_foreign(self, x, y) > 0;
}

/* Слот счётчика юнита: линейный поиск, вставка в первый пустой.
 * NULL — таблица полна (юнит выпадает из выборки). */
static occ_slot *occ_slot_get(void *unit)
{
    int i;

    for (i = 0; i < OCC_UNITS; i++) {
        if (g_tbl[i].unit == unit) {
            return &g_tbl[i];
        }
        if (g_tbl[i].unit == NULL) {
            g_tbl[i].unit = unit;
            g_tbl[i].n = 0;
            return &g_tbl[i];
        }
    }
    return NULL;
}

void mob_occ_unit_tick(void *unit, int unit_id, long tick)
{
    occ_slot *sl;
    long n;
    int code;
    int fault = 0;
    int cx = -1, cy = -1, cz = -1;
    int px = -1, py = -1, pz = -1;
    unsigned int t0 = 0xFFFFFFFFu, t1 = 0xFFFFFFFFu, t2 = 0xFFFFFFFFu;
    long s1 = -1, s2 = -1;

    if (unit == NULL || !g_on || unit_id <= 0) {
        return;                  /* OCC-строка выключена или ordinal неизвестен */
    }
    sl = occ_slot_get(unit);
    if (sl == NULL) {
        return;                  /* таблица переполнена */
    }
    n = ++sl->n;
    if (n != 1 && (n % g_every) != 0) {
        return;                  /* выборка: первый тик юнита и каждый K-й */
    }
    ld_crash_enter(7);           /* stage 7 (H1/H3), no-op off */
    __try {
        const unsigned char *u = (const unsigned char *)unit;
        void *gctx = *(void * const *)(u + OCC_UNIT_OFF_AI);

        px = *(const int *)(u + OCC_UNIT_OFF_MOVE + 0);
        py = *(const int *)(u + OCC_UNIT_OFF_MOVE + 4);
        pz = *(const int *)(u + OCC_UNIT_OFF_MOVE + 8);
        t0 = *(const unsigned int *)(u + OCC_UNIT_OFF_TARGET + 0);
        t1 = *(const unsigned int *)(u + OCC_UNIT_OFF_TARGET + 4);
        t2 = *(const unsigned int *)(u + OCC_UNIT_OFF_TARGET + 8);
        if (gctx != NULL) {
            const void *tri = *(void * const *)(
                (const unsigned char *)gctx + OCC_CTX_OFF_TRI);

            if (tri != NULL) {
                cx = ((const int *)tri)[0];
                cy = ((const int *)tri)[1];
                cz = ((const int *)tri)[2];
            }
            s1 = *(const long *)((const unsigned char *)gctx + OCC_AI_OFF_S1);
            s2 = *(const long *)((const unsigned char *)gctx + OCC_AI_OFF_S2);
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        /* Сбой любого разыменования — вся строка в sentinel'ах. */
        cx = cy = cz = -1;
        px = py = pz = -1;
        t0 = t1 = t2 = 0xFFFFFFFFu;
        s1 = s2 = -1;
        fault = 1;
    }
    code = fault ? -1 : battle_trace_current_code();
    ld_info("OCC tick=%ld unit=%d cx=%d cy=%d cz=%d px=%d py=%d pz=%d "
            "t0=%08x t1=%08x t2=%08x s1=%ld s2=%ld code=%d",
            tick, unit_id, cx, cy, cz, px, py, pz, t0, t1, t2, s1, s2, code);
    ld_crash_leave();
}
