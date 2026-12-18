#!/bin/sh
# tools/branch-test.sh — тест ГІЛОК РІШЕНЬ без root, без записів у sysfs і без
# фізичного витягування блоку живлення.
#
# Працює виключно через --dry-run + тестові override A715_FORCE_* (вони свідомо
# діють ЛИШЕ у dry-run, щоб не можна було «виправдати» фіктивною подією
# реальний запис). Справжню подію AC->Battery підтверджуємо окремим кроком
# верифікації (README.md -> "Verification", крок 2).
#
# Використання:
#   sh tools/branch-test.sh [шлях-до-скрипту]
# (типово usr/lib/a715-power/a715-cpu-tune у корені репозиторію)

set -u

S=${1:-$(dirname "$0")/../usr/lib/a715-power/a715-cpu-tune}
[ -x "$S" ] || S=./usr/lib/a715-power/a715-cpu-tune
if [ ! -f "$S" ]; then
    printf 'скрипт не знайдено: %s\n' "$S" >&2
    exit 1
fi

pass=0
fail=0

# check ONLINE PROFILE GPU EXPECTED_PL EXPECT_REASON_SUBSTRING
# reason перевіряється окремо, бо PL_BAT і PL_BAT_HYBRID типово однаково 15 W —
# без нього тест не розрізняв би «батарея» і «батарея + жива dGPU».
check() {
    out=$(A715_FORCE_ONLINE=$1 A715_FORCE_PROFILE=$2 A715_FORCE_GPU=$3 sh "$S" --dry-run 2>&1)
    got=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/constraint_0_power_limit_uw|\1|p' | head -1)
    got_epp=$(printf '%s\n' "$out" | sed -n 's|.*echo \([a-z_]*\) > .*/energy_performance_preference|\1|p' | head -1)
    got_cap=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/scaling_max_freq|\1|p' | head -1)
    got_nt=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/intel_pstate/no_turbo|\1|p' | head -1)
    got_why=$(printf '%s\n' "$out" | sed -n 's|.*\[\([a-z0-9+,-]*\)\].*|\1|p' | head -1)
    if [ "$got" = "$4" ] && [ "$got_cap" = 4100000 ] && [ "$got_nt" = 0 ] &&
       [ -n "${5:-}" ] && printf '%s' "$got_why" | grep -q -- "$5"; then
        printf 'PASS  online=%s profile=%-11s dgpu=%-6s -> PL1=%-9s EPP=%-18s cap=%s nt=%s [%s]\n' \
            "$1" "$2" "$3" "$got" "$got_epp" "$got_cap" "$got_nt" "$got_why"
        pass=$((pass + 1))
    else
        printf 'FAIL  online=%s profile=%-11s dgpu=%-6s -> PL1=%-9s (чекали %s) EPP=%-18s cap=%s nt=%s [%s] reason~%s\n' \
            "$1" "$2" "$3" "${got:-∅}" "$4" "${got_epp:-∅}" "${got_cap:-∅}" "${got_nt:-∅}" "${got_why:-∅}" "${5:-∅}"
        fail=$((fail + 1))
        printf '%s\n' "$out" | sed 's/^/        | /'
    fi
    return 0
}

printf '=== гілки рішень a715-cpu-tune (%s) ===\n' "$S"

# AC: профіль визначає PL1
check 1 balanced    off 32000000 'ac+balanced'
check 1 performance off 45000000 'ac+performance'
check 1 power-saver off 15000000 'ac+power-saver'
# AC + невідомий профіль -> безпечний fallback balanced (32 W)
check 1 unknown     off 32000000 'ac+balanced'
# Battery: PL_BAT незалежно від профілю, але з GPU_AWARE_TDP — PL_BAT_HYBRID
check 0 balanced    off    15000000 'on-battery$'
check 0 performance off    15000000 'on-battery$'
check 0 power-saver off    15000000 'on-battery$'
check 0 balanced    active 15000000 'on-battery+dgpu-active'

printf '\n=== invariant: що скрипт ПРОСИТЬ у стелі частот і Turbo (усі гілки) ===\n'
printf ' scaling_max_freq = 4100000, no_turbo = 0 — перевірено в кожному check() вище\n'
printf ' Це перевірка наміру (dry-run), а не фактичного стану. На батареї ядро\n'
printf ' зрізає ці значення (ROUND4 §5.7k, 2026-12-18): `no_turbo` дає EPERM,\n'
printf ' а запис 4100000 у `scaling_max_freq` повертає rc=0, лишаючи 2200000.\n'
printf ' Тобто однаковість цієї осі зберігається між гілками, але на батареї\n'
printf ' вона не є досяжною — і цей тест свідомо не твердить зворотного.\n'

printf '\nпідсумок: PASS=%d FAIL=%d\n' "$pass" "$fail"
[ "$fail" = 0 ] || exit 1
exit 0
