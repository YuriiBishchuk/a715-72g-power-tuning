# a715-72g-power-tuning

[English](README.md) · **Українська** ·
![build-deb](https://github.com/YuriiBishchuk/a715-72g-power-tuning/actions/workflows/build-deb.yml/badge.svg)

Подієва (без жодного циклу опитування) схема живлення CPU для
**Acer Aspire A715-72G** — Intel Core i7-8750H (Coffee Lake-H, Charmeleon_CFS,
BIOS V1.26), Pop!_OS 24.04 (noble), ядро 7.2.15-76070215-generic, systemd 255.4.

Мета: тримати **андервольт Core −175 mV / Cache −125 mV** і **PL1 32 W на AC /
15 W на батареї**, не втрачаючи при цьому **Turbo до 4.1 GHz для 1–2 потоків на AC**
і не вимикаючи жодного штатного теплового захисту.

Межа, без якої це твердження було б неправдою: **на батареї Turbo недоступне
не через нашу схему, а через апаратну поведінку платформи** — зникнення живлення
змусує ядро зрізати стелю до `2200000 kHz` (базова частота i7-8750H) і поставити
`no_turbo=1`, причому запис у `no_turbo` дає EPERM. Виміряно 2026-12-18 під час
фізичного A5: §2 нижче і `ROUND4.md` §5.7k.

Усі числа — з вимірювань, а не з підручників: `ROUND4.md` §4.12 (межі turbo),
§4.13 (PL1-sweep 15/20/25/32/45 W, 5/5 PASS), §4.14 (30-хв стрес D-32:
≈83 °C, ≈32 W, ≈3.18 GHz all-core, 0 подій ядра/WHEA/i915).

`ROUND4.md` — повний протокол цих вимірювань, і він свідомо не входить у репозиторій
(серійні номери, імена хостів, абсолютні шляхи). Тому посилання на його §4.12–§5.7l
вказують на документ, якого тут немає: числа на графіках згенеровано з CSV скриптом
`tools/make-charts.py`, решта чисел у тексті — значення, зафіксовані в тому протоколі
під час відповідної перевірки.

Ті самі CSV (з них згенеровано фігури) теж не комічені:
`.gitignore` виключає `*.csv`, `*.log`, `*.out` — це сирі дампи з тестової
машини. Перегенерувати фігури з них: `python3 tools/make-charts.py --data <каталог з CSV>`.


---

## 1. Чому саме така архітектура

Проблема цієї платформи: **thermald** керує RAPL як власним охолоджувальним
пристроєм. Його рядок запуску:

```
/usr/sbin/thermald --systemd --dbus-enable --adaptive
```

І всередині нього є клас `rapl_controller`, який пише
`constraint_0_power_limit_uw` напряму (рядки бінарника: `rapl_controller`,
`rapl_controller_dram`, `cthd_sysfs_cdev_rapl::read_ppcc_power_limits`,
`_power_limit_uw`). Саме він протягом §4.13 **6 разів** за 12 хвилин повертав PL1
до підпису `45 000 000` / `42 750 000` µW. Звідси й «42.75 W», яке виглядало як
зламане обмеження: це **легітимна термічна компенсація thermald** — 45 W мінус
один крок 5 %.

Тому варіант «1-секундний bash-вартовий, який пише 32000000 назад» —
це просто війна двох процесів за один регістр. Замість неї:

| Шар | Механізм | Чи є polling |
|---|---|---|
| Завантаження | `a715-cpu-tune.service` (`Type=oneshot`, без `RemainAfterExit`) | ні |
| AC вставлено / витягнуто | udev-правило на `SUBSYSTEM=="power_supply", KERNEL=="ACAD"` → `TAG+="systemd"` + `ENV{SYSTEMD_WANTS}` | ні |
| Після сну | `/usr/lib/systemd/system-sleep/60-a715-cpu-tune` → повторно тригерить uevent ACAD (той самий шлях, що й udev-подія) | ні |
| Зміна профіля живлення (**опційно**) | `a715-profile-watch.service` — блокується на читанні D-Bus-сигналу `com.system76.PowerDaemon.PowerProfileSwitch` | ні, але це єдиний резидентний процес у схемі |
| Хто пише PL1 | **лише** `a715-cpu-tune` (thermald позбавлено RAPL-пристрою) | — |

Усі три основні приводи — штатні механізми цього дистрибутива, а на цій машині
вже є робочі прецеденти:

* `/usr/lib/udev/rules.d/80-amd-ppt.rules` — `SUBSYSTEM=="power_supply"` +
  `ENV{POWER_SUPPLY_ONLINE}` + `RUN+=`;
* `/usr/lib/systemd/system-sleep/amd-ppt` — після сну робить
  `udevadm trigger /sys/class/power_supply/AC`;
* `/etc/udev/rules.d/10-system76-driver-energystar-wakeonlan.rules` — та сама
  подія через `ATTR{online}=="1"/"0"`;
* `grub-common.service` — прецедент post-resume-юніта
  (`After=/WantedBy=suspend.target hibernate.target hybrid-sleep.target`).

Четвертий привід свідомо **опційний** і вмикається окремою командою (§4), бо це
єдиний довгоживучий процес. Без нього схема лишається повністю подієвою. Дірка в
тому, що system76-power на перемиканні профіля пише власну стелю частот, а раніше
вважалося, що єдиний вихід — ручний `systemctl restart`. Виміряно 2026-12-18
(`ROUND4.md` §5.7h): подія є, і це саме `PowerProfileSwitch`, а не `PropertiesChanged`.

**Тепловий захист НЕ вимкнено.** thermald лишається `enabled` + `active` і
зберігає `Processor` (ACPI processor_thermal, реальний cdev зі станами 0…10),
`intel_powerclamp` (cur 0 / max 100) і шлях через `max_perf_pct`. З порядку
компенсації прибрано **лише один рядок** — `rapl_controller`. Апаратні
TCC/PROCHOT і critical trip-point'и BIOS не чіпаються взагалі.

`cpu-heatguard.service` (oneshot, який писав `echo 85 > max_perf_pct`) після
цього не потрібен: він був костилем для відсутнього андервольту й сам
конфліктував із нашою стелею частот (DBG-подія `DRIFT-FREQ 18:16:51`). Його
лишається лише `disable`, файл юніта не видаляється — це частина відкату.

---

## 2. Матриця режимів

Профіль читається з D-Bus `net.hadess.PowerProfiles` (`ActiveProfile`), куди
пишуть саме штатні перемикачі COSMIC; fallback — CLI `system76-power profile`
(там імена `Battery`/`Balanced`/`Performance`, `Battery` нормалізується у
`power-saver`).

| Стан живлення | Профіль | PL1 | EPP | `scaling_max_freq` | `no_turbo` | WOL `en*` |
|---|---|---|---|---|---|---|
| AC | `balanced` | `PL_AC_BALANCED` = 32 W | `balance_performance` | 4100000 | 0 | `g` |
| AC | `performance` | `PL_AC_PERF` = 45 W | `balance_performance` † | 4100000 | 0 | `g` |
| AC | `power-saver` | `PL_POWER_SAVER` = 15 W | `balance_power` | 4100000 | 0 | `g` |
| Battery | будь-який | `PL_BAT` = 15 W | `balance_power` | 4100000 ‡ | 0 ‡ | `d` |
| Battery + жива dGPU | будь-який | `PL_BAT_HYBRID` = 15 W | `balance_power` | 4100000 ‡ | 0 ‡ | `d` |

Те саме схематично, від події до запису (числа взято з `etc/a715-power/config.env`,
це схема, не вимірювання):

![Що саме просить скрипт на кожну подію](docs/img/decision-flow.svg)

† Виміряно 2026-12-18 (ROUND4 §5.7j): клітинка EPP у цьому рядку **не виконується** —
і це не помилка реалізації. `system76-power profile performance` ставить
`scaling_governor=performance`, а ядро (`intel_pstate`) при такому governor'і
відхиляє запис у `energy_performance_preference` (і повторна спроба вручну через
3 с теж `rc=1` — це не гонка). Від 2026-12-18 19:35 скрипт це враховує:
він попередньо читає `scaling_governor`, не намагається писати і дає **один**
короткий рядок у журнал замість 12 `WARN`. Усе решта з рядка
працює: `PL1=45000000`, `max_freq=4100000`, `no_turbo=0`. Практично це не
суперечить наміру: під governor `performance` процесор і так не стримується за
частотою, тож EPP там — формальність (це висновок з механіки `intel_pstate`, а не
окреме вимірювання: ми виміряли лише те, що запис відхиляється). У власному профілі
(`balanced`) запис EPP працює як належне — 12/12 CPU.

‡ Клітинки `scaling_max_freq` і `no_turbo` у двох Battery-рядках — це **намір
скрипту, а не фактичний стан**. Виміряно 2026-12-18 (ROUND4 §5.7k): втрата живлення
призводить до `intel_pstate: Turbo disabled by BIOS or unavailable on processor`,
`cpuinfo_max_freq` стає `2200000`, `no_turbo` — `1`. Наш запис `4100000` при цьому
повертає `rc=0` без помилки, але значення лишається `2200000` (мовчазний clamp), а
запис `no_turbo=0` — `EPERM`. Повернення живлення знімає блокування саме собою (19:56:00:
`no_turbo=0`, `cap=4100000` на 12/12, запис знову приймається). Наслідок: рядок
журналу `scaling_max_freq = 4100000 kHz на 12 CPU` на батареї **правдивий лише про
намір** — `w()` рахує успіхом запис без помилки, тому й число CPU тут не доводить
факту. Див. також §7.

Завжди, у кожному рядку: MSR 0x150 = Core −175 / Cache −125 mV, площини iGPU
(`IGPU_MSR` = plane 1 GT, `IGPU_UNSLICE_MSR` = plane 4 iGPU Unslice) **типово не
записуються** — обидві мають стояти в `0`. Сходи 0 / −30 / −50 / −65 mV на обох
площинах проганялися окремо 2026-12-18 (ROUND4 §5.7): стабільно, без жодного
i915 GPU HANG і без артефактів, але й **без вимірюваного виграшу** у Вт чи °C —
шум перевищує очікуваний ефект на порядок. PL2 і
`constraint_0_time_window_us` (27 983 872) **не чіпаються**.

`no_turbo=0` + `scaling_max_freq=4100000` зберігаються в кожному AC-рядку і в
`power-saver` — саме це й потрібно, щоб 1–2 потоки йшли в буст до 4.1 GHz, поки
решта ядер тримаються в PL1. **На батареї ця вісь не працює**: скрипт просить ті самі
4100000/0, але ядро зрізає їх до 2200000/1 (‡ вище, ROUND4 §5.7k). Тобто
«15 W на батареї з Turbo» у попередніх редакціях цього README було твердженням про
намір, а не про виміряний стан; на AC (будь-який профіль) воно справджується.

**EPP `balance_power`: ядро його приймає** — перевірено живим записом у
`cpu0/cpufreq/energy_performance_preference` (прочитано назад `balance_power`,
потім повернуто `balance_performance`). Якщо в реальному користуванні з'являться
затримки при перших кліках/скролі — поверніть `EPP_BAT=balance_performance` у
`config.env` і запишіть це в §5.7.

---

## 3. Шляхи: два пакети, FHS-дзеркало, ручна установка

Репозиторій — дзеркало FHS: те, що лежить тут під `etc/` і `usr/`, майбутній
`dpkg-buildpackage` розкладе по двох пакетах через `debian/<package>.install`:

| Пакет | Що несе | Навіщо окремо |
|---|---|---|
| `a715-72g-power-tuning` | конфіг, скрипти, юніт, udev-правило, sleep-хук | працює і в `integrated`, жодної залежності від nvidia |
| `a715-72g-nvidia-tuning` | лише два `/etc/modprobe.d/a715-nvidia-*.conf` | окрема `Conffiles`, знімається без втрати CPU-схеми; у `integrated` — інертний |

Головний пакет лише `Recommends` nvidia-пакет (не `Depends`), бо на цьому
ноутбуці dGPU може бути вимкнена апаратно.

| Файл | У репозиторії | У `.deb` | При ручній установці |
|---|---|---|---|
| Конфіг | `etc/a715-power/config.env` | `/etc/a715-power/config.env` | те саме (conffile вручну) |
| Скрипт | `usr/lib/a715-power/a715-cpu-tune` | `/usr/lib/a715-power/a715-cpu-tune` | те саме |
| Слухач профіля | `usr/lib/a715-power/a715-profile-watch` | `/usr/lib/a715-power/a715-profile-watch` | те саме |
| Helper thermald | `usr/lib/a715-power/a715-thermald-rapl` | `/usr/lib/a715-power/a715-thermald-rapl` | те саме |
| Статус | `usr/bin/a715-power-status` (symlink) | `/usr/bin/a715-power-status` | той самий symlink |
| CLI-ім'я | `usr/bin/a715-cpu-tune` (symlink) | `/usr/bin/a715-cpu-tune` | той самий symlink |
| Юніт | `usr/lib/systemd/system/a715-cpu-tune.service` | `/usr/lib/systemd/system/` | те саме |
| Юніт слухача | `usr/lib/systemd/system/a715-profile-watch.service` | `/usr/lib/systemd/system/` | те саме, але **без** авто-увімкнення |
| udev | `usr/lib/udev/rules.d/99-a715-cpu-tune.rules` | `/usr/lib/udev/rules.d/` | те саме |
| Sleep-хук | `usr/lib/systemd/system-sleep/60-a715-cpu-tune` | `/usr/lib/systemd/system-sleep/` | те саме |
| NVIDIA | `etc/modprobe.d/a715-nvidia-*.conf` | `/etc/modprobe.d/` | **не встановлювати до переходу в hybrid** |
| Бекап thermald | — (створюється при `strip`) | `/var/lib/a715-power/…xml.orig` | `/var/lib/a715-power/…xml.orig` |

Юніт і udev-правило лежать у `/usr/lib`, а не в `/etc` — точно там, де їх кладе
пакет. Локальна правка при цьому залишається можлива: `systemctl edit` створює
drop-in, а копія правила в `/etc/udev/rules.d/` перекриває файлову частину за
конвенцією udev. Один шлях і для пакета, і для ручної установки робить відкат (§8)
однотипним: видаляється рівно те, що встановлювалося.

**Стан хоста на 2026-12-18 (після A2/A3 і після встановлення слухача):**
усі рядки таблиці, крім NVIDIA-конфігів (їх свідомо не клали до переходу в
`hybrid`), ВСТАНОВЛЕНІ вручну за цим же розділом, `md5sum` кожного збігся з
еталонним (деталі й побічний ефект для `thermald` — §6.1).
`a715-cpu-tune.service` = `enabled` (oneshot, після кожного запуску `inactive` —
так задумано, щоб udev перечитував юніт кожну подію), `a715-profile-watch.service`
= `enabled` + `active` (ввімкнено 18:23:43 свідомо вручну), `cpu-heatguard.service` =
`disabled/inactive` (файл юніта не видалявся — він на місці),
`/etc/thermald/thermal-cpu-cdev-order.xml`
= стрипнутий (`rapl_controller` прибрано, бекап оригіналу з md5
`6bbb6d648ba2c70b9635e843818beebb` лежить у `/var/lib/a715-power/`),
`PL1 = 32000000`, `MSR 0x150` = Core −175 / Cache −125.
Перевірки §6.0 виконувалися й на копії в `/tmp`, і на встановленій копії.

### Встановлення з релізу

Готовий `.deb` — це збірка CI, прикріплена до тега
[v1.0.0](https://github.com/YuriiBishchuk/a715-72g-power-tuning/releases/tag/v1.0.0),
md5 `3f7b1bc4ea9ecf0f9a45cdce5268f0dc`. Ставити так:

```sh
sudo apt-get install -y --no-install-recommends \
  -o Dpkg::Options::=--force-confold ./a715-72g-power-tuning_1.0.0_all.deb
```

Обидва прапорці з'явилися не з зайвої обережності, а з першого справжнього
встановлення на цьому хості (2026-12-18, 22:45):

- `--no-install-recommends`: головний пакет має `Recommends:
  a715-72g-nvidia-tuning (= 1.0.0)`, тому `sudo apt install ./…deb` із типовим
  `APT::Install-Recommends` тягне той пакунок за собою. В режимі `integrated`
  він не потрібен: dGPU знята з PCI-шини, а площини iGPU вимкнено
  (`IGPU_MSR=0`).
- `--force-confold`: якщо `/etc/a715-power/config.env` покладено вручну (рядок
  «При ручній установці» у таблиці вище), dpkg не має про нього запису як про
  власний conffile і вважає його «файлом, створеним вами або скриптом», тому
  ставить інтерактивне питання
  `*** config.env (Y/I/N/O/D/Z) [default=N] ?`.
  `DEBIAN_FRONTEND=noninteractive` цього питання **не** прибирає, тож у
  неінтерактивному сеансі (ssh, CI, скрипт) встановлення зависає назавжди. З
  `--force-confold` dpkg пише `==> Using current old file as you requested.` і
  кладе версію мейнтейнера поруч як `config.env.dpkg-dist` — жодне з наших
  значень не змінюється.


## 4. Використання

```sh
a715-power-status                      # стан проти цілей; працює без root
sudo systemctl restart a715-cpu-tune   # перечитати config і застосувати
sh /usr/lib/a715-power/a715-cpu-tune --dry-run   # що робитиме, без записів
                                      # і без рядків у журналі — dry-run
                                      # свідомо не пише в journalctl
sudo touch /etc/a715-power/disable     # МИТТЄВЕ вимкнення всього (kill-switch)
sudo rm /etc/a715-power/disable        # повернути
journalctl -t a715-cpu-tune --since=-1h
sudo systemctl enable --now a715-profile-watch.service   # слухач перемикання профіля
sudo systemctl disable --now a715-profile-watch.service  # вимкнути його назад
journalctl -t a715-profile-watch --since=-10m
```

Зміна профілю в COSMIC **не генерує** подій boot / udev ACAD / sleep, тож без
окремого слухача після неї лишається стеля частот від system76-power. Виміряно
2026-12-18 (`ROUND4.md` §5.7h): демон пише на `Balanced` стелю **2 200 000 kHz**, а
на `Battery` — 2 050 000 + `no_turbo=1`, тобто ламає саму ідею налаштування, і
робить це миттєво. Подія на шині є — це `com.system76.PowerDaemon.PowerProfileSwitch`
(прилітає на всіх чотирьох шляхах запису, на відміну від `PropertiesChanged`).
Тому: або вмикаєте `a715-profile-watch.service` (подієвий, без опитування,
~2.8 МБ RAM, ~9 мс CPU на весь запуск), або після кожного перемикання робите
`sudo systemctl restart a715-cpu-tune`. Третій варіант — не чіпати нічого й
просто перемкнути живлення: udev-подія зробить те саме.

---

## 5. Графіка: integrated / hybrid / nvidia (GTX 1050 Ti)

Режим перемикає **тільки** штатний `system76-power`, і зміна вимагає
перезавантаження:

```sh
system76-power graphics                 # поточний режим (зараз: integrated)
system76-power graphics switchable      # так, платформа switchable
system76-power graphics power           # стан живлення dGPU: off (discrete)
sudo system76-power graphics hybrid     # PRIME: iGPU рендерить екран, dGPU доступна
sudo system76-power graphics nvidia     # dGPU веде екран напряму
sudo system76-power graphics integrated # назад; потім reboot
```

| Режим | Що робить dGPU | `10de` у PCI-дереві | Роль наших modprobe-файлів |
|---|---|---|---|
| `integrated` (зараз) | повністю вимкнена | **немає** | інертні; `system76-power.conf` містить `blacklist nvidia` + `alias nvidia off` |
| `hybrid` | жива, але рендерить через iGPU (PRIME) | є, `runtime_status` `active`/`suspended` | обидва `a715-nvidia-*.conf` починають працювати |
| `nvidia` | веде дисплей | є, постійно `active` | i2c-blacklist + coarse PM |

`GPU_AUTO_SWITCH=0` у конфігу — свідомо: скрипт **ніколи** не перемикатиме режим
графіки сам, бо це рве сесію й вимагає reboot.


**Реальний вивід наживо (режим `integrated`, без root, 2026-12-18, ДО встановлення A2/A3):**

```text
== a715-power status: Acer Aspire A715-72G ==
power      : AC (ACAD/online=1), BAT1=100%
profile    : balanced  (джерело: net.hadess.PowerProfiles)
graphics   : integrated  |  dGPU power: off (discrete)
nvidia PCI : немає на шині (dGPU повністю вимкнена — норма для integrated)
PL1        : 45000000 uW   | ціль 32000000 uW (ac+balanced)
PL2/window : 56250000 uW / 27983872 us  (не чіпаємо)
no_turbo   : 0  | ціль 0
perf_pct   : max=100% min=19%
scaling_max: 4100000 x12  | ціль 4100000
EPP        : balance_performance x12  | ціль balance_performance
MSR 0x150  : n/a (потрібен root)  (read-back завжди 0x0 на цьому SKU)
MSR 0x1A2  : n/a (потрібен root)  TCC_OFFSET_ENABLED=0 TCC_OFFSET=0
unit       : a715-cpu-tune.service = active:inactive enabled:not-found
unit       : thermald.service = active:active enabled:enabled
unit       : cpu-heatguard.service = active:active enabled:enabled
unit       : com.system76.PowerDaemon.service = active:active enabled:enabled
kill-switch: відсутній
conf       : /etc/a715-power/config.env
```

`MSR 0x150` та `MSR 0x1A2` потребують root; решта показників читається без
нього. Рядок `PL1 : 45000000 uW | ціль 32000000 uW` — чесне свідчення того,
що на момент запису схему ще не поставлено в автозапуск: скрипт запускався
лише вручну і лише в режимі `--dry-run`. Після A2/A3 два рядки цього знімка
застаріли: `a715-cpu-tune` тепер `enabled:enabled`, а `cpu-heatguard` —
`enabled:disabled, active:inactive` (актуальний readback — §6.1 і `ROUND4.md` §5.7a).

### Як перевірити, чи 1050 Ti справді спить

```sh
a715-power-status
# graphics   : hybrid  |  dGPU power: auto (discrete)
# nvidia PCI : 0000:01:00.0 suspended nvidia 1
```

(Це очікуваний вигляд у `hybrid`; наживо ще не знімався — ноут досі в
`integrated`, і саме той вивід продубльовано вище без змін.)

Показчик — третє поле (`driver`) і друге (`runtime_status`):

* `runtime_status = suspended` + `enable = 1` — карта у low-power (D3cold),
  а не «просто вимкнена»;
* `runtime_status = active` — хтось тримає карту відкритою (`nvidia-smi`,
  PRIME-rendering, `i2c_nvidia_gpu`);
* порожньо / `немає на шині` — режим `integrated`, карти фізично немає
  на шині.

Після сну/пробудження:

```sh
systemctl suspend                    # і розбудити кришкою або кнопкою
a715-power-status                    # знову очікуємо suspended
journalctl -b -t a715-cpu-tune --since=-10min | tail
cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_status
```

`0x02` (`NVreg_DynamicPowerManagement=0x02`, fine-grained Runtime D3cold) тут
**не використовується**: на Pascal GP107 у цьому BIOS — відоме джерело
залиплого D3 / чорного екрана. Подробиці вмикання-вимикання modprobe-файлів і
`update-initramfs -u` — `README.nvidia.md`.

---

## 6. Верифікація: що вже пройдено, а що ще ні

### 6.0 Статичні gates — проходяться без root і без жодного запису

```sh
# усі шел-скрипти пакета (9 файлів; debian/rules — не шел, це `#!/usr/bin/make -f`)
for f in $(grep -rlE '^#!/(bin/(ba)?sh|usr/bin/env (ba)?sh)' . | sort); do dash -n "$f"; done
sh  tools/branch-test.sh                                  # 8/8 PASS
python3 tools/check-text.py .                             # 0 підозрілих слів
python3 tools/fix-chars.py .                              # латинські двійники
udevadm verify usr/lib/udev/rules.d/99-a715-cpu-tune.rules # Success: 1, rc=0
```

Статичні gates на 2026-12-18 виконано на живому хості Pop!_OS: рівно дев'ять
шел-скриптів — три в `usr/lib/a715-power/` (`a715-cpu-tune`, `a715-profile-watch`,
`a715-thermald-rapl`), sleep-хук, `tools/branch-test.sh` і обидві пари
`debian/*.postinst|postrm` — проходять справжній `dash -n` → `checked=9 fail=0`.
Це саме `dash`, а не `bash` і не локальний `sh`: у збірковому контейнері `dash`
відсутній, тому перевірку пущено на хості. `branch-test` дає 8/8 PASS, `udevadm
verify` — `Success: 1, Fail: 0`. Що з цього вже встановлено — §6.1.

Дві чесні примітки:

* `systemd-analyze verify` на файлі з репозиторію повертає `rc=1` з єдиним
  зауваженням `Command /usr/lib/a715-power/a715-cpu-tune is not executable` —
  це скарга на відсутність ще не встановленого файла. На встановленій копії обидва
  юніти (`a715-cpu-tune.service` і `a715-profile-watch.service`) дають `rc=0` —
  саме так це й перевірялося 2026-12-18 перед `enable` слухача.
* `--dry-run` (а отже й `branch-test`) **не пише в журнал** — `log()` у dry-режимі
  свідомо обходить `logger` і друкає `DRYLOG` у stderr.

1. Гілки рішень без root: `sh tools/branch-test.sh` → 8/8 PASS
   (не потребує ні фізичного вимкнення БЖ, ні root).
2. Атрибуція PL1 при 32 W під 10-15 хв навантаження **без вартового** — **PASS (A4)**:
   446 семплів × 2 с і 4932 × 20 мс, `constraint_0_power_limit_uw = 32000000` скрізь,
   0 переходів; термічний захист видно по `max_perf_pct = 90` рівно на PL2-піку.
3. AC → Battery → AC фізично: миттєве 32000000 ↔ 15000000 — **PASS (A5)**:
   39 608 семплів × 20 мс, `online` 1→0→1, `PL1` 32000000→15000000→32000000, рівно
   два переходи; затримка подія→`PL1` **0.644 с** на розряд і **0.430 с** на заряд.
   Протокол і числа — §6.2, `ROUND4.md` §5.7c і §5.7l.
4. Suspend/Resume: хук `60-a715-cpu-tune` має зловити `post`, а юніт —
   перезастосувати — **PASS (A6)**: три справжні S3-цикли, у кожному `post suspend ->
   udevadm trigger ACAD`, повне `done (…)` і новий `CPU_OUT_OF_SPEC` у ту саму секунду
   (це і є доказ перезапису MSR 0x150, бо прапор забруднення після першого разу не
   змінюється); слухач пережив сни без перезапуску (`NRestarts=0`). Рядок-свідок має
   бути саме `post suspend`, бо `mem_sleep = [deep]`. Деталі — `ROUND4.md` §5.7l.
5. Фінал: 30-хв прогін D-32 без вартового, порівняно з §4.14 — **PASS (A7)**:
   952 рядки, PL1 32000000 у кожному, `no_turbo=0`, `cap=4100000`, 0 подій ядра,
   31.94 W / 82.5 °C / 3166 MHz (проти 31.95 / 83.0 / 3178 у §4.14).
6. Слухач перемикання профіля на живому хості (п'ять перевірок) — **PASS**: §6.3.

### 6.1 Встановлено на хості 2026-12-18 (A2 + A3)

Файли покладено вручну за §3 (на той момент `dh` ще не було встановлено; збірку
з пакунка перевірено пізніше того ж вечора — див. §6.2); md5 усіх шести
збіглися з еталонними з репозиторію. Що це дало наживо:

| що | результат |
|---|---|
| `systemctl enable a715-cpu-tune` + старт | `Result=success`, `ExecMainStatus=0`, PL1 `45000000 → 32000000` |
| джерело профіля | `net.hadess.PowerProfiles` (D-Bus, не CLI-фолбек) |
| WOL | `enp6s0f1 = g`; `enx966cd66372cc` — `ethtool` відмовив, залоговано й проігноровано |
| `a715-thermald-rapl strip` | бекап `/var/lib/a715-power/thermal-cpu-cdev-order.xml.orig` md5 `6bbb6d64…`; `diff` — рівно один видалений рядок; новий md5 `845906c2…` |
| `systemctl restart thermald` | `active/running`, `Result=success`, файл розпарсено без помилки |
| `systemctl disable --now cpu-heatguard` | `enabled:disabled`, `active:inactive`, файл (260 B) цілий, `max_perf_pct` лишився `100` |
| udev-подія | `udevadm trigger --action=change …/ACAD` → юніт перезапустився, `ExecMainStartTimestamp` збігся з тригером до секунди |
| sleep-хук | ручний виклик `…/system-sleep/60-a715-cpu-tune post` → rc=0 і перезастосування (на той момент справжнього сну ще не було; і оскільки `mem_sleep = s2idle [deep]`, аргумент `$2` буде `suspend`, не `s2idle` — три пізніші реальні сни це підтвердили, §5.7l) |
| dry-run на встановленій копії | `branch-test` 8/8 PASS, дельта журналу **0** рядків |
| `a715-power-status` без аргументів | працює без root; `--status` не пише в журнал жодного рядка |

**Актуальний зріз 19:35.** Речення на початку цього підрозділу — про момент
A2+A3, тоді файлів було шість. Після появи слухача на хості лежить дев'ять
артефактів, і кожен збігається з репозиторієм: `config.env` `165370b9…`,
`a715-cpu-tune` `79212cac…` (змінено вдруге за вечір — правка (б), ROUND4 §5.7j),
`a715-profile-watch` `ee56d671…`,
`a715-thermald-rapl`, `60-a715-cpu-tune`, обидва `.service`, udev-правило
`a26ad16d…` і два символічні посилання в `/usr/bin`. Усі чотири скрипти мають
**0755** — і це не формальність: `ExecStart` у обох юнітах запускає скрипт
напряму, без інтерпретатора (як саме цю ваду було знайдено і чому живі перевірки
її не показали — `debian/README.source`).

Дрібниця, яка виявилася не дрібницею: `a715-power-status` і `a715-cpu-tune` — це
один файл (два символічних посилання на нього), тому поведінка без аргументу
залежить від імені виклику.
Спершу `a715-power-status` без аргументів мовчки виходив із rc=0 (це був
`--apply` під звичайним користувачем). Тепер за іменем `a715-power-status`
типово йде `--status`, за `a715-cpu-tune` — `--apply`; явний прапорець
перебиває ім'я в будь-який бік.

Кроки 3–4 потребували фізичної участі (витягнути й повернути блок живлення,
справжній присип/пробудження) і їх зроблено того ж вечора: обидва протоколи з
готовими командами — `ROUND4.md` §5.7c, результат — §6.2 нижче.

### 6.2 A5/A6 наживо й збірка пакунка (2026-12-18, 19:46–20:40)

Фізичні переходи (ваші): витягнути БЖ о 19:52, повернути о 19:56, сон 19:57→19:59,
сон 20:10→20:11, перезавантаження 20:14, сон 20:38→20:39. Що виміряно:

| перевірка | результат |
|---|---|
| `ACAD/online` 1→0→1 | так, обидва рази; `PL1` 32000000→15000000→32000000 |
| затримка подія→`PL1` (20-мс семплер) | **0.644 с** на розряд, **0.430 с** на заряд |
| реакція слухача на кабель | **немає** (правильно: це не зміна профіля) |
| sleep-хук після кожного з трьох снів | `post suspend -> udevadm trigger ACAD` + `done (…)` |
| перезапис MSR 0x150 після resume | новий `CPU_OUT_OF_SPEC` у ту саму секунду (pid 872539, 883809, 25596) |
| слухач після снів | юніт не гас: `NRestarts=0`, `MainPID=1334` той самий |
| `suspend_stats` (boot 0) | `success=1 fail=0 failed_resume=0` |
| стеля частот на батареї | **не досяжна**: `cap=2200000`, `no_turbo=1` попри запис 4100000/0 (ROUND4 §5.7k) |
| збірка `.deb` на Ubuntu 24.04 | `dpkg-buildpackage -us -uc -b` → rc=0, обидва пакунки; `lintian --fail-on error` → rc=0 (лише 5 `W:`) |
| режими у зібраному пакунку | 4 × `0755`, 2 симлінки в `/usr/bin`, `a715-profile-watch.service` не авто-увімкнений, `config.env` у conffiles |

Після перезавантаження стан хоста знову збігається з репозиторієм: **усі 8 md5
однакові** (`79212cac…` для `a715-cpu-tune`), чотири скрипти — `0755`, два
символічні посилання на місці.

**Дріфт цього дерева після правки одруків (2026-12-18, 22:25).**
Два файли репозиторія вже НЕ збігаються з встановленими на хості:
`config.env` -> `4eb7a689…` (на хості `165370b9…`) та
`a715-thermald-rapl` -> `de2b25df…` (на хості `f0dd9f91…`).
`diff` обох пар чіпляє лише коментарі (один рядок і два рядки), тож
поведінка не змінилася — живий хост навмисно НЕ перезаписано: на ньому
досі та сама копія, на якій зроблено всі перевірки §6.2. Інші шість md5 збігаються. Синхронізація цих двох — звичайне оновлення
пакунка: `config.env` є conffile, тому dpkg сам запитає, що робити.

Окремо — увесь пайплайн воркфлоу прогнано локально **зі свіжого клону коміченого
дерева** (репетиція CI, її лог у репозиторій не потрапляє): клон — 34 файли, жодного
`.log`/`.csv`/`.out`; гейт тексту 0/0; `dash -n` 9/9; `branch-test` PASS=8 FAIL=0;
збірка rc=0 і обидва пакунки; `lintian --fail-on error` rc=0 при 5 `W:` (три
`maintainer-script-calls-systemctl` і два `no-manual-page` — обидва класи свідомо не
заглушені, причина в кінці файла воркфлоу).

Репетиція на дереві 1.0.0 (той самий пайплайн, тільки тим, що експорт `git archive` замість `git clone`, щоб не тягнути історію): 38
звичайних файлів і 2 симлінки, жодного `.csv`/`.log`/`.out`; гейт тексту 0/0;
`dash -n` 9/9; `branch-test` PASS=8 FAIL=0; `dpkg-buildpackage -us -uc -b` rc=0 і
обидва пакунки з версією `1.0.0`; перевірка вмісту бере назву `.deb` зі
`dpkg-parsechangelog -S Version` (раніше версія була вписана у воркфлоу, тож
bump провалив би саме цей крок); `lintian --fail-on error` rc=0 при тих
самих 5 `W:`. Фігури їдуть у пакунку: `/usr/share/doc/a715-72g-power-tuning/
docs/img/*.svg`, тому відносні посилання README не рвуться і після
встановлення.

Локальна репетиція не підмінила сам CI: перший справжній прогін на раннері
`ubuntu-24.04` (run `50367767903`, 2026-12-18 19:07 UTC) зупинився на кроці
«Збірка пакунків» — `dpkg-checkbuilddeps: error: Unmet build dependencies:
build-essential:native`. Уся різниця — на GitHub-раннері `build-essential`
відсутній, а на робочій машині він уже встановлений; решта кроків до того місця
(гейт тексту, `dash -n`, `branch-test`) пройшли. Крок встановлення виправлено:
додано `build-essential` і контрольний `command -v gcc`, щоб така різниця
середовищ була видна в логу, а не ховалася за наступною помилкою.

Другий прогін (`50368604755`, 54 с) відкрив наступний шар тієї самої хвороби:
`branch-test.sh` витягував `scaling_max_freq` і EPP із рядків `DRY-WRITE`, а ті
друкуються лише для CPU, які скрипт знайшов у `/sys/devices/system/cpu/cpu*/cpufreq`.
На раннері-VM таких 0 («на 0 CPU»), тому всі вісім перевірок впали з `cap=∅ EPP=∅`,
тоді як удома на 12 CPU вони були PASS=8. Тест зроблено герметичним: основне
джерело — рядок `done (…)` (намір скрипта), рядки запису лишилися перехресною
перевіркою, а розбіжність джерел тепер сама по собі FAIL. Живість підтверджено
мутантами (локальна перевірка, її лог у репозиторій не потрапляє): стеля
3800000 → FAIL=8; брешливий `done (… max_freq=2400000)` при чесних рядках запису →
FAIL=8; 0 CPU → PASS=8; явний шлях без біта +x → rc=1 з помилкою, а не тиха
підміна на інший файл (саме так перші два м'ютанти спочатку хибно «пройшли»).

Третій прогін на справжньому раннері — **зелений**: run `50370937203`, push на
`a298ace`, 2026-12-18 19:24 UTC, 62 с; усі кроки (гейт тексту, `dash -n`,
`branch-test`, збірка обох пакунків, перевірка режимів у `.deb`,
`lintian --fail-on error`) PASS. Саме з нього бейдж угорі файла вперше став
зеленим.

Четвертий прогін — на самому тегованому коміті: run `50382614506`, push на `34cb655`,
2026-12-18 20:32 UTC, 55 с, **11/11 кроків PASS**. Окремо — крок «Перевірити вміст і
режими зібраного пакунка»: саме він на справжньому раннері підтвердив, що назву `.deb`
тепер беруть з `dpkg-parsechangelog -S Version`, а не з вписаного руками `0.1.0`.
Бейдж угорі файла показує не цей, а найсвіжіший прогін на `master` — п'ятий: run
`50390307139`, push на `e4ee37e` (документаційний коміт), 2026-12-18 21:17 UTC,
success, 1 хв 41 с. Тобто бейдж відображає останній успішний запуск, а не той,
що підтвердив назви `.deb`.

**Перше справжнє встановлення пакунка з релізу (2026-12-18, 22:45).** До того моменту
пакунок на хості не був встановлений через dpkg взагалі — файли було покладено вручну
(§3), тож ішлося про перше встановлення, а не про оновлення. Асет тега `v1.0.0`
завантажено, його md5 `3f7b1bc4…` збігся з задокументованим, поставлено з тими самими
прапорцями, що й у §3; `dpkg -s a715-72g-power-tuning` → `install ok installed`,
`Version: 1.0.0`, `dpkg --audit` чисто, nvidia-пакунок не постав. Діф зрізу «до» і
«після», знятого одним і тим самим скриптом:

| пункт | результат |
|---|---|
| `config.env` | md5 `165370b9…` **той самий** — наші значення не затерті; версію мейнтейнера dpkg поклав поруч як `config.env.dpkg-dist` |
| `a715-thermald-rapl` | `f0dd9f91…` → `de2b25df…`: єдина зміна вмісту і одночасно зняття половини задокументованого дріфту (різниця лише в коментарях) |
| `a715-cpu-tune` | md5 `79212cac…` не змінився, тож цитати §6.1 і §6.2 досі правдиві |
| бекап thermald | `thermal-cpu-cdev-order.xml.orig` md5 `6bbb6d64…` той самий; `a715-thermald-rapl status` → `rapl: ПРИБРАНИЙ`, thermald `active`/`enabled` |
| симлінки `/usr/bin` | стали відносні (`../lib/a715-power/a715-cpu-tune`), резолвляться, `a715-power-status` без аргументу → rc=0 |
| юніти | обидва `enabled`; слухач `active`, `NRestarts=0`; `postinst` свідомо перезапустив його (MainPID змінився), інакше в пам'яті лишився б старий код |
| стан після | `PL1=32000000`, `scaling_max=4100000 x12`, `EPP=balance_performance x12`, `no_turbo=0`, `profile=balanced` |

Проба перемикання на живому хості: `performance` → PL1 `32000000 → 45000000`
за **369 мс**, повернення `balanced` → `45000000 → 32000000` за **556 мс**; у
журналі ланцюжок повний — `сигнал PowerProfileSwitch (джерело: busctl monitor
--match)` → `--apply` → `done (PL1=45000000 … core=0x80000011e9a00000
cache=0x80000211f0000000 …)`, `NRestarts=0` в обох напрямках. Під `performance`
EPP лишається `performance x12`, бо ядро приймає запис EPP лише під governor
`powersave` — задокументоване нижче обмеження відтворилося слово в слово,
включно з «один рядок пропуску, нуль `WARN`». Побічний ефект самої проби:
`system76-power` при перемиканні змінює і підсвітку (100 % → 40 %) і назад її
не повертає — повернули вручну.

Графік нижче зібрано з `watch-A7.csv` — ті самі 952 рядки перевірки A7, суто
стандартною бібліотекою (`tools/make-charts.py`), тому крива й числа в тексті не
можуть розійтися. Текст на фігурах — англійською, бо `docs/img/` спільний для
обох README.

![32 хвилини навантаження при PL1 = 32 W](docs/img/a7-sustained-load.svg)

### 6.3 Слухач перемикання профіля: встановлено й перевірено наживо

Покладено тими ж шляхами, що й решту (§3); `dash -n` → rc=0,
`systemd-analyze verify` на встановленому юніті → rc=0,
`systemctl enable --now` створив
`/etc/systemd/system/multi-user.target.wants/a715-profile-watch.service`.
Стан після старту: `active (running)`, `MemoryCurrent=2.8 МБ` з 32 МБ ліміту,
`CPU=9 ms`, `NRestarts=0`.

| перевірка | що зроблено | результат |
|---|---|---|
| один перехід | `system76-power profile battery` | 1 сигнал → 1 `--apply`; `cap` назад `4100000`, `no_turbo=0` |
| no-op | той самий профіль двічі поспіль | **0** сигналів і **0** застосувань — детектор не шумить |
| згортання серії | 5 паралельних перемикань за <1 с | 3 сигнали (два були no-op) → **1** застосування; debounce 0.4 с працює |
| чужий шлях запису | `busctl set-property net.hadess… ActiveProfile s performance` | теж 1 `--apply` — слухач не прив'язаний до CLI |
| перечіпляння | `kill` саме того `busctl`, що живе в cgroup юніта | журнал: «потік сигналів завершився … перечіпляю через 2 с», новий `busctl` <6 с, наступне перемикання знову дає 1 `--apply`; `NRestarts=0` — systemd юніт навіть не перезапускав |
| перемикання профіля не зведене нанівець | `EPP = balance_performance на 12 CPU` і `PL1 (constraint_0_power_limit_uw) = 32000000` у журналі після `--apply` | слухач повертає саме стелю частот; PL1 і EPP лишаються за матрицею §2 |
| чистий readback 18:38 і 18:40 | `done (PL1=32000000 epp=balance_performance max_freq=4100000 no_turbo=0 …)` після повернення на `balanced` | стан хоста після всіх тестів — правильний |
| пропуск EPP під чужим governor'єм (19:35) | `system76-power profile performance`, далі `profile balanced` | **0** рядків `WARN`, **один** рядок `EPP 'balance_performance' пропущено на 12 CPU: scaling_governor=performance`; `PL1=45000000` і стеля 4100000 при цьому застосовані; на поверненні — `EPP = balance_performance на 12 CPU` без рядка «пропущено» |

Обмеження, знайдене під час цих же перевірок (ROUND4 §5.7j): на переході в
`performance` запис EPP відхиляється ядром, бо s76 ставить
`scaling_governor=performance` — і це **не** гонка: вручну через 3 с теж `rc=1`.
Спершу це давало 12 рядків `WARN` на кожне перемикання; від 19:35 `apply_epp`
попередньо читає `scaling_governor` і пропускає запис з одним коротким рядком
(варіант (б) з трьох запропонованих).

Треба пам'ятати про читання журналів: **рядок `done (… epp=X …)` друкує намір,
а не факт**. Справжній результат — у рядку `EPP = X на N CPU` вище нього.
Твердження «матриця не зламана» я спершу вивів саме з `done`-рядка і зняв, коли
побачив `на 0 CPU`.

Щодо `max_perf_pct`. На `Battery`-профілі демон ставить 50, і наш скрипт його свідомо
НЕ пише: це охолоджувальний пристрій thermald. У тих самих логах за ~3 хвилини той
показник сам пройшов 50 → 90 → 100, тож власний запис 100 був би рівно тією «війною
двох процесів за один регістр», від якої вся схема втекла (§1).

---

## 7. Відомі обмеження (чесно)

* **Перемикання профіля — подія, але не та, на яку здавалося.** Раніше цей
  пункт стверджував, що «перемикання профіля не є подією», і це було НЕПРАВДОЮ:
  виміряно 2026-12-18 (`ROUND4.md` §5.7h), що `net.hadess.PowerProfiles` і
  `org.freedesktop.UPower.PowerProfiles` — це той самий процес (`system76-power`,
  pid 1122) з трьох різних з'єднань, і на реальному CLI-перемиканні вони не
  видають ЖОДНОГО сигналу. Видає його рідний
  `com.system76.PowerDaemon.PowerProfileSwitch` — саме на нього тепер і слухає
  `a715-profile-watch.service` (опційний юніт, вмикається вручну; чому не
  `PropertiesChanged` — таблиця чотирьох шляхів у §5.7h). Що лишається обмеженням: це
  єдиний довгоживучий процес у схемі (~2.8 МБ, CPU ~0, бо блокування на читанні),
  і він залежить від того, що демон на шині є.
* **З увімкненим слухачем перемикання профіля більше не занижує стелю частот.** Це
  свідомий вибір, а не побічний ефект: `Power Saver` і `Balanced` й далі отримують
  свій `PL1` і `EPP` (матриця §2 — на power-saver це 15 W і `balance_power`), але
  `scaling_max_freq` і `no_turbo` щоразу повертаються до 4 100 000 / 0. Якщо треба
  саме навпаки — вимкніть слухача (`systemctl disable --now
  a715-profile-watch.service`) і перемикання профіля працюватиме «як у стоку».
* **На профілі `performance` наш EPP не застосовується.** `system76-power profile
  performance` ставить `scaling_governor=performance`, а ядро при такому governor'і
  відхиляє запис у `energy_performance_preference` (ROUND4 §5.7j). Скрипт враховує
  це заздалегідь: читає `scaling_governor`, не намагається писати і лишає в журналі
  один короткий рядок замість 12 `WARN`. Це не скасовує призначення рядка: стеля
  частот там і так максимальна, тож EPP на нього не вплине
  (висновок з механіки, див. вище). Інші три осі того рядка матриці (`PL1`, стеля,
  `no_turbo`) застосовуються нормально.
* **Андервольт не читається назад, і «нульовий» запис його не скасовує.** На цьому
  SKU `rdmsr -p 0 0x150` завжди повертає `0x0` — і до, і після запису. А виміряно
  2026-12-18 (A9c, `ROUND4.md` §5.7g), що й `wrmsr -p 0 0x150 0` — **no-op**: біт 63
  команди OC-mailbox є write-enable, тому слово з нульовим бітом 63 не є командою
  взагалі, і старі offset лишаються активними. Скасовується лише явним `offset=0`
  по кожній площині (команда в §8). Ефект підтверджується не readback, а ватами при
  закріпленій частоті: **12.14 W проти 18.89 W** на 2.0 GHz (−35.7 %) для
  Core −175 / Cache −125. Це середнє по повторних фазах (`U`/`U2` проти `E`/`E2`)
  обох прогінів; окремі фази й графік — §8.
* **MSR 0x150 volatile.** Зникає при reboot, S4/S5 і в ідеалі при s2idle.
  Тому й sleep-хук, а не «застосувати один раз на boot».
* **TCC offset — заготовка, і, схоже, заблокована прошивкою.** Виміряно
  2026-12-18: `rdmsr -p 0 0x1A2` = `0x85640000`, тобто TjMax (bits 23:16) = 100 °C,
  TCC offset (bits 29:24) = 5 °C, біт 31 = 1. У документації Intel біт 31 цього MSR
  — «TCC Offset Written Lock», тож поле, виставлене прошивкою, незмінне без зняття
  локу: наш запис найпевніше просто ігнорувався б. Read-modify-write закладений,
  але вмикається лише свідомо і з повторним зчитуванням.
* **CPU-стеля не видна в sysfs-трипах.** `x86_pkg_temp` має
  `trip_point_*_temp = -274000` (passive, вимкнено), єдиний реальний критичний
  поріг — `pch_cannonlake` 115000 м°C. Тротлінг робить внутрішній TCC процесора, а
  не ACPI-зона, тому єдиний видимий лічильник —
  `/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count` (базове
  значення цього завантаження: 27816; відлік «чи стало гірше» ведемо від нього).
* **`enx*` теж потрапляє під WOL-фільтр** `en*` — це 1:1 копія фільтра
  System76 (`ENERGYSTAR_WAKEONLAN_SCRIPT`). На події переходу на батарею для
  USB-мережевого адаптера `ethtool` поверне помилку — ми це логуємо й ігноруємо.
* **Збірку пакунка перевірено — раніше цей пункт стверджував протилежне.** 2026-12-18
  на Ubuntu 24.04 (той самий реліз, що й у CI) `dpkg-buildpackage -us -uc -b` дає
  rc=0 і обидва `.deb`, а `lintian --fail-on error` — rc=0 (лише 5 `W:`, жодної
  помилки). Твердження «`dh` на машині немає, тож `debian/` — чернетка» було
  правдою станом на 18:xx і стало хибним після встановлення `debhelper` (§6.2).
* **На батареї стеля частот і Turbo не досяжні — і це не наша помилка.** Втрата
  живлення змушує ядро поставити `no_turbo=1` і зрізати `cpuinfo_max_freq` до
  `2200000`; запис `no_turbo=0` дає EPERM, а запис `4100000` у `scaling_max_freq`
  повертає `rc=0` без помилки, але значення лишається `2200000` (мовчазний clamp).
  Повернення БЖ знімає блокування саме собою. Наслідок для читання журналів:
  рядок `scaling_max_freq = 4100000 kHz на 12 CPU` на батареї правдивий лише про
  намір (ROUND4 §5.7k).
* **Чи доходить сигнал перемикання профіля після resume — не перевірено.** Слухач
  пережив три сни без перезапуску, але жодного перемикання профіля після пробудження
  ми не робили, тож «подія після resume буде доставлена» лишається неперевіреною
  гілкою; хук сна цю дорогу не замінює (ROUND4 §5.7l).
* **Після пробудження гретер не приймав пароль (спостереження користувача).**
  2026-12-18 у проміжку 19:59:11–20:11:54 — рівно 20 рядків
  `pam_unix(cosmic-greeter:auth): authentication failure`, усі після пробуджень
  (перший через 8 с після першого), тоді як SSH у тому ж буті працював (440
  `Accepted publickey`). Після перезавантаження о 20:14 невдалих спроб більше не
  було. Наші файли не торкаються PAM, введення чи дисплейної сесії; який саме
  рядок дійшов до `pam_unix`, з журналу не видно, тому причину не встановлено, а
  повторного фізичного експерименту свідомо не робили (ROUND4 §5.7l).

---

## 8. Відкат (точні команди)

```sh
# 1. Миттєвим «вимкнути все, але не чіпати файли»:
sudo touch /etc/a715-power/disable && sudo systemctl restart a715-cpu-tune.service 2>/dev/null
#    (слухача чіпати не треба: kill-switch перевіряє сам a715-cpu-tune на кожному
#     застосуванні, тож слухач лишиться живим, але робитиме нічого)
#    Скасування андервольту — ЯВНИМ offset=0 по кожній площині (біт 63 = write-enable):
for p in 0 1 2 4; do sudo wrmsr -p 0 0x150 $(printf '0x80000%x1100000000' $p); done

# 2. Повернути керування RAPL до thermald:
sudo /usr/lib/a715-power/a715-thermald-rapl restore && sudo systemctl restart thermald

# 3. Повний відкат до заводського стану:
#    УВАГА: фрагмент юніта і udev-правило лежать у /usr/lib (пакетна частина), НЕ в
#    /etc; а бекап thermald — у /var/lib/a715-power, який ми видаляємо останнім.
sudo cp /var/lib/a715-power/thermal-cpu-cdev-order.xml.orig \
        /etc/thermald/thermal-cpu-cdev-order.xml && sudo systemctl restart thermald
sudo systemctl disable --now a715-cpu-tune.service
sudo systemctl disable --now a715-profile-watch.service   # якщо вмикали
sudo rm -f /usr/lib/systemd/system/a715-cpu-tune.service /usr/lib/udev/rules.d/99-a715-cpu-tune.rules \
          /usr/lib/systemd/system/a715-profile-watch.service \
          /usr/lib/systemd/system-sleep/60-a715-cpu-tune /usr/bin/a715-power-status \
          /usr/bin/a715-cpu-tune /usr/lib/a715-power/a715-cpu-tune \
          /usr/lib/a715-power/a715-profile-watch /usr/lib/a715-power/a715-thermald-rapl
sudo rm -rf /etc/a715-power /var/lib/a715-power
sudo systemctl daemon-reload && sudo udevadm control --reload
for p in 0 1 2 4; do sudo wrmsr -p 0 0x150 $(printf '0x80000%x1100000000' $p); done
sudo systemctl revert thermald.service
sudo systemctl enable --now cpu-heatguard.service   # юніт не видалявся — він на місці
```

**Чому не `sudo wrmsr -p 0 0x150 0`.** Ця команда раніше була в цьому розділі, і вона
хибна. Виміряно двічі з різними порядками фаз (A9c, `ROUND4.md` §5.7g), і обидва рази
однаково: у `uvcheck3` (порядок `U → Z → E → U2 → E2`) після неї споживання при
закріплених 2.0 GHz лишається **12.00 W**, тобто андервольт досі активний, тоді як
явний `offset=0` у тому ж прогіні дає **18.71 W** і **18.90 W**; у `uvcheck2`
(`U → E → Z → E2 → U2`) фаза `Z` стоїть уже після стоку й показує **18.95 W** проти
**19.05 W** у `E`. Прогіни не суперечать одне одному — вони доводять той самий закон:
нульове слово не має біта 63, тобто не є командою, тому `Z` лишає стан рівно таким,
яким він був до неї. Те, що `rdmsr` після цього показує `0x0`, нічого не доводить: на
цьому SKU він показує `0x0` завжди.

![Андервольт: споживання пакета при закріплених 2.0 GHz](docs/img/undervolt-power.svg)

![Ті самі прогіни: температура пакета](docs/img/undervolt-temp.svg)

**Як перевірити, що скасувалося насправді** (це єдиний чесний readback тут):

```sh
for i in $(seq 0 11); do echo 2000000 | sudo tee /sys/devices/system/cpu/cpu$i/cpufreq/scaling_max_freq >/dev/null; done
for i in $(seq 0 11); do taskset -c $i sha256sum /dev/zero & done
sleep 25   # вийти на плато
e1=$(cat /sys/class/powercap/intel-rapl:0/energy_uj); sleep 10
e2=$(cat /sys/class/powercap/intel-rapl:0/energy_uj)
echo "Пакет: $(echo "scale=2; ($e2-$e1)/10000000" | bc) W"
kill $(jobs -p)
for i in $(seq 0 11); do echo 4100000 | sudo tee /sys/devices/system/cpu/cpu$i/cpufreq/scaling_max_freq >/dev/null; done
```

~12 W — offset досі активний; ~19 W — скасовано. Або просто `sudo systemctl start
a715-cpu-tune.service`, щоб повернути профіль назад.

Після повного відкату стан має бути: `PL1 = 45000000`, `PL2 = 56250000`,
`no_turbo = 0`, `scaling_max_freq = 4100000`, `max_perf_pct = 100`,
`md5 /etc/thermald/thermal-cpu-cdev-order.xml =
6bbb6d648ba2c70b9635e843818beebb`, `cpu-heatguard` = enabled+active. `MSR 0x150`
у цей список не входить свідомо — `rdmsr` на ньому неінформативний (§7).

---

## 9. Roadmap — зовнішній R&D-трек щодо dGPU

Це не обіцянка функції, а зафіксовані першопричини, через які `README.nvidia.md`
лишається «експериментальною» частиною. Усі п'ять посилань перевірено через
`api.github.com` 2026-12-18; статуси — на дату перевірки.

| референсія | статус | чому це саме наш випадок |
|---|---|---|
| [`nvdriver/nvdriver` #747](https://github.com/nvdriver/nvdriver/issues/747) | open | «Field Report: GP107 (GeForce GTX 1050 Ti, `10de:1c82`) brings up, no CUDA, no display» — той самий чіп, що стоїть у цьому ноутбуці |
| [`nvdriver/nvdriver` PR #332](https://github.com/nvdriver/nvdriver/pull/332) | open, обговорюваний | «Enable GP107 CUDA runtime and automatic boost» — без нього CUDA на чистому драйвері не стартує |
| [`nvdriver/nvdriver` #488](https://github.com/nvdriver/nvdriver/issues/488) | open (bug, потрібен волонтер) | «Pascal: runtime cannot start on a GPU the system firmware did not POST (cold-POST exists only for GV100)» — ключовий блокер: у режимі `integrated` прошивка не ініціалізує dGPU під час POST |
| [`juv4uk/gp107-nvidia-re`](https://github.com/juv4uk/gp107-nvidia-re) | активний | нотатки реверс-інжинірингу + чисті C-проби до ioctl ABI Pascal GP107 — сировина замість чорної скриньки |
| [`pop-os/pop` #4133](https://github.com/pop-os/pop/issues/4133) | closed (виконано) | «Kernel 7.2.6 upgrade fails DKMS for nvidia 580.173.02, and apt upgrade cannot move the driver to 595» — операційний ризик саме цього хоста |

Порядок робіт, коли трек рухатиметься:

1. Стежити за #747 → #332 → #488 саме в такому порядку: `brings up` уже є,
   `CUDA runtime` — у PR, а `cold-POST` (#488) — той, без якого `integrated`-перемикання
   нічого не дасть. Жодних дій у цьому пакеті, доки #488 не отримає реалізації.
2. Профілювати dGPU лише в `hybrid`/`nvidia` і ніколи автоматично:
   `GPU_AUTO_SWITCH=0` не змінювати, бо перемикання графіки вимагає reboot
   (`system76-power graphics`), а reboot — це втрата андервольту (MSR 0x150 volatile).
3. Після кожного оновлення ядра перевіряти `dkms status` для `nvidia/580.178.04`
   (урок #4133: на цьому хості він зібраний під `6.18.7` і `7.2.15`, а
   `/boot/vmlinuz` → `7.2.15`; нове ядро без зібраного модулю = зворот
   на `nouveau`/`integrated`).

---

## 10. Ліцензія

MIT — див. `LICENSE` і `debian/copyright`. Формат WOL-дії та udev-правила
натхненний `system76-driver` (`actions.py`), але код написано з нуля.
