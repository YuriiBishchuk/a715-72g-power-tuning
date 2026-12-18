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
if [ ! -f "$S" ]; then
    printf 'скрипт не знайдено: %s\n' "$S" >&2
    exit 1
fi
if [ ! -x "$S" ]; then
    # Мовчазна підміна файлу — це окремий мертвий тест: без цього рядка
    # м'ютант без біта +x тихо перетворювався на перевірку оригіналу, і
    # `PASS=8` не означав би, що перевіряли саме підмінений файл. Скрипт
    # викликається через `sh "$S"`, тому +x не потрібен за змістом — але якщо
    # шлях задано явно, підміни не буде: краще явна помилка.
    if [ -n "${1:-}" ]; then
        printf 'помилка: %s не виконується; дайте chmod +x (тихо підміняти на інший файл свідомо не будемо)\n' "$S" >&2
        exit 1
    fi
    S=./usr/lib/a715-power/a715-cpu-tune
fi

pass=0
fail=0

# check ONLINE PROFILE GPU EXPECTED_PL EXPECT_REASON_SUBSTRING
# reason перевіряється окремо, бо PL_BAT і PL_BAT_HYBRID типово однаково 15 W —
# без нього тест не розрізняв би «батарея» і «батарея + жива dGPU».
#
# Чому два джерела значень. Рядки `DRY-WRITE: echo … > …/scaling_max_freq` і
# `…/energy_performance_preference` друкуються лише для CPU, які скрипт реально
# перелічив із /sys/devices/system/cpu/cpu*/cpufreq. На GitHub-раннері (VM) таких
# директорій немає взагалі, тож dry-run дає «на 0 CPU» і обох рядків не видає —
# через це тест був зелений удома (12 CPU) і провалився в CI: PASS=0 FAIL=8,
# прогін 50368604755. Тому основне джерело — рядок `done (…)`: це намір скрипта,
# він не залежить від машини. Рядки запису лишаються перехресною перевіркою там,
# де CPU є: якщо обидва джерела присутні й різняться — це справжній баг.
check() {
    out=$(A715_FORCE_ONLINE=$1 A715_FORCE_PROFILE=$2 A715_FORCE_GPU=$3 sh "$S" --dry-run 2>&1)
    got=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/constraint_0_power_limit_uw|\1|p' | head -1)
    w_epp=$(printf '%s\n' "$out" | sed -n 's|.*echo \([a-z_]*\) > .*/energy_performance_preference|\1|p' | head -1)
    w_cap=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/scaling_max_freq|\1|p' | head -1)
    w_nt=$(printf '%s\n' "$out" | sed -n 's|.*echo \([0-9]*\) > .*/intel_pstate/no_turbo|\1|p' | head -1)
    dl=$(printf '%s\n' "$out" | sed -n 's|.*DRYLOG done (\(.*\)).*|\1|p' | head -1)
    d_epp=$(printf '%s' "$dl" | sed -n 's|.*epp=\([a-z_]*\).*|\1|p')
    d_cap=$(printf '%s' "$dl" | sed -n 's|.*max_freq=\([0-9]*\).*|\1|p')
    d_nt=$(printf '%s' "$dl" | sed -n 's|.*no_turbo=\([0-9]*\).*|\1|p')
    n_cpu=$(printf '%s\n' "$out" | sed -n 's|.*kHz на \([0-9]*\) CPU.*|\1|p' | head -1)
    got_epp=${w_epp:-$d_epp}
    got_cap=${w_cap:-$d_cap}
    got_nt=${w_nt:-$d_nt}
    got_why=$(printf '%s\n' "$out" | sed -n 's|.*\[\([a-z0-9+,-]*\)\].*|\1|p' | head -1)
    agree=1
    [ -z "$w_epp" ] || [ "$w_epp" = "$d_epp" ] || agree=0
    [ -z "$w_cap" ] || [ "$w_cap" = "$d_cap" ] || agree=0
    [ -z "$w_nt" ]  || [ "$w_nt"  = "$d_nt"  ] || agree=0
    if [ "$agree" = 1 ] && [ "$got" = "$4" ] && [ "$got_cap" = 4100000 ] && [ "$got_nt" = 0 ] &&
       [ -n "${5:-}" ] && printf '%s' "$got_why" | grep -q -- "$5"; then
        printf 'PASS  online=%s profile=%-11s dgpu=%-6s -> PL1=%-9s EPP=%-18s cap=%s nt=%s cpu=%-3s [%s]\n' \
            "$1" "$2" "$3" "$got" "$got_epp" "$got_cap" "$got_nt" "${n_cpu:-∅}" "$got_why"
        pass=$((pass + 1))
    else
        printf 'FAIL  online=%s profile=%-11s dgpu=%-6s -> PL1=%-9s (чекали %s) EPP=%-18s cap=%s nt=%s cpu=%-3s [%s] reason~%s збіг-джерел=%s\n' \
            "$1" "$2" "$3" "${got:-∅}" "$4" "${got_epp:-∅}" "${got_cap:-∅}" "${got_nt:-∅}" "${n_cpu:-∅}" "${got_why:-∅}" "${5:-∅}" "$agree"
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
