/* sites_melee.cpp — рычаг радиуса мили: detour FUN_00447 7b0 (SetAttackRanges).
 *
 * Оригинал (0x4477b0, 23 байта) — тривиальный сеттер двух float-полей
 * объекта: `[ecx+0xfc] = a`, `[ecx+0x100] = b`, `ret 8`. Оба поля —
 * КВАДРАТЫ дистанций: предикат CheckAttackDistance (0x4477d0) сравнивает
 * `dx² + dz²` с `[esi+0xfc]`, затем с `[esi+0x100]` (коды 1/2).
 * Вызывающий — `MentalityObject.SetAttackRanges(a, b)` из каждого `ani_*.py`
 * (у большинства 2.0/2.0, у части 1.0/2.0), т.е. радиус ≈ 1.41.
 *
 * Рычаг: env `LDHOOK_MELEE_MUL=<f>` (дефолт не задан → хук не ставится)
 * умножает оба поля на f², т.е. увеличивает радиус ровно в f раз.
 * Сайт — полная замена функции (тело из 4 инструкций), состояние стека
 * и thiscall-конвенция (ret 8) сохранены побайтово.
 */
#include <windows.h>
#include <stdlib.h>

#include "ldhook_internal.h"

#define MELEE_ENV        "LDHOOK_MELEE_MUL"
#define MELEE_OFF_RANGE1 0xfc     /* unit+0xfc — ближний квадрат дистанции */
#define MELEE_OFF_RANGE2 0x100    /* unit+0x100 — дальний квадрат дистанции */

static float g_melee_mul = 1.0f;
static volatile LONG g_melee_calls = 0;
static volatile LONG g_melee_dbg = 0;

/* Разбор env при initldhook. 1 = хук нужен. */
int melee_init(void)
{
    const char *s = ld_cfg_get(MELEE_ENV);
    float f;

    g_melee_mul = 1.0f;
    if (s == NULL || *s == '\0') {
        return 0;
    }
    f = (float)atof(s);
    if (!(f > 0.0f) || f == 1.0f) {
        ld_info("melee: %s=%s -> хук не ставится (нужно f > 0 и f != 1)",
                MELEE_ENV, s);
        return 0;
    }
    g_melee_mul = f;
    ld_info("melee: %s=%g -> SetAttackRanges x%g (радиус x%g)",
            MELEE_ENV, (double)f, (double)(f * f), (double)f);
    return 1;
}

/* cdecl-тело: (this, bits(a), bits(b)). Умножение — только при mul != 1. */
static void __cdecl melee_set_impl(void *self_, unsigned int abits,
                                   unsigned int bbits)
{
    unsigned char *self = (unsigned char *)self_;
    float a, b;
    long n = InterlockedIncrement(&g_melee_calls);

    if (n == 1) {
        ld_info("melee: hook FIRED (first SetAttackRanges)");
    }
    memcpy(&a, &abits, sizeof(a));
    memcpy(&b, &bbits, sizeof(b));
    a *= g_melee_mul;
    b *= g_melee_mul;
    memcpy(self + MELEE_OFF_RANGE1, &a, sizeof(a));
    memcpy(self + MELEE_OFF_RANGE2, &b, sizeof(b));

    if (ld_rate(&g_melee_dbg, 4, 512)) {
        ld_debug("melee: call %ld ranges -> %g %g", n, (double)a, (double)b);
    }
}

/* Трамплин: вход — E9 из 0x4477b0, ecx = this, [esp+4] = a, [esp+8] = b.
 * Порядок push: после eax/edx слоты сдвинуты на 8, поэтому b читается как
 * [esp+16], затем a — тоже [esp+16] (сдвиг после первого push). */
__declspec(naked) void melee_hook(void)
{
    __asm {
        push eax
        push edx
        push dword ptr [esp + 16]             /* arg2 = b */
        push dword ptr [esp + 16]             /* arg1 = a */
        push ecx                              /* this */
        call melee_set_impl
        add  esp, 12
        pop  edx
        pop  eax
        ret  8
    }
}

