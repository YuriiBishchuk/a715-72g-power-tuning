# a715-72g-nvidia-tuning — GTX 1050 Ti (Pascal GP107)

Другий пакет з цього репозиторію. Містить ДВА файли в `/etc/modprobe.d/` і нічого
більше: жодного демона, жодного юніта, жодної зміни режиму графіки.

| Файл | Що робить | Зразок у System76 |
|---|---|---|
| `a715-nvidia-i2c.conf` | `blacklist i2c_nvidia_gpu` + `alias i2c_nvidia_gpu off` | `blacklist_nvidia_i2c` → `system76-driver_i2c-nvidia-gpu.conf` |
| `a715-nvidia-pm.conf` | `options nvidia NVreg_DynamicPowerManagement=0x01` | `nvidia_coarse_power_management` → `nvidia-runtimepm.conf` |

## Чи безпечно це зараз, у `integrated`?

Так, і це перевірено на машині, а не припущено:

```
$ system76-power graphics
integrated
$ system76-power graphics power
off (discrete)
$ ls /sys/bus/pci/devices/*/vendor | xargs grep -l 0x10de
(порожньо — dGPU взагалі не з'являється на шині)
$ ls /sys/module | grep -i nvidia
(порожньо — жодного модуля nvidia не завантажено)
$ modprobe -n --show-depends nvidia | grep insmod
(порожньо — /etc/modprobe.d/system76-power.conf містить blacklist nvidia + alias nvidia off)
```

Тобто обидва наші файли в `integrated` **інертні**: `blacklist` для модуля, який
і так не завантажується, і `options` для модуля, який заблоковано іншим файлом.
Вони знадобляться лише якщо ви самі перейдете в `hybrid` або `nvidia`.

## Порядок файлів у `/etc/modprobe.d` (перевірено експериментом)

Це не очевидна річ, тож перевірено локально в `/tmp` через `modprobe -C <dir> -n
--show-depends nvidia`:

1. **Різні параметри з різних файлів об'єднуються** в один `insmod ... AAA=1
   BBB=2 CCC=3`. Тому наш `NVreg_DynamicPowerManagement=0x01` НЕ скасовує
   `NVreg_PreserveVideoMemoryAllocations=1` і `NVreg_TemporaryFilePath=/var` із
   `nvidia-graphics-drivers-kms.conf` (це файл пакета `nvidia-driver-580`).
2. **Однаковий параметр у двох файлах** потрапляє в `insmod` двічі, і ядро бере
   **останній**. Останній — той, що йде пізніше за сортуванням імен.
   `a715-*` сортується на початку алфавіту, тому перевизначити чужий параметр
   звідси неможливо. Якщо колись знадобиться перевизначення — називайте файл
   `zz-...`.

## Вмикання / вимикання

```sh
# ВМИКНУТИ (файли вже на місці — вони просто лежать у /etc/modprobe.d):
sudo update-initramfs -u            # ранні стадії також мають бачити blacklist
sudo reboot

# ВИМКНУТ:
sudo rm -f /etc/modprobe.d/a715-nvidia-i2c.conf /etc/modprobe.d/a715-nvidia-pm.conf
sudo update-initramfs -u
sudo reboot
```

`update-initramfs -u` потрібен тому, що initramfs копіює `/etc/modprobe.d` у
early userspace; без нього зміна набуде чинності лише на реальній кореневій
системі, а модуль `nvidia` завантажується саме там — тобто формально можна і без
нього, але це єдиний спосіб гарантувати узгодженість.

## Перемикання режиму графіки — тільки вручну

```sh
sudo system76-power graphics hybrid      # PRIME; потрібен reboot
sudo system76-power graphics nvidia      # dGPU веде дисплей; потрібен reboot
sudo system76-power graphics integrated  # назад; потрібен reboot
```

Скрипт `a715-cpu-tune` НИКОЛИ не викликає ці команди: у конфігу стоїть
`GPU_AUTO_SWITCH=0`, і змінювати це не рекомендується, бо перемикання режиму
сеансу не переживає.

## Як зрозуміти, чи карта справді спить

```sh
a715-power-status
# graphics   : hybrid  |  dGPU power: auto (discrete)
# nvidia PCI : 0000:01:00.0 suspended nvidia 1
```

Це приклад очікуваного виводу — наживо його ще не знімали, бо ноут досі в
`integrated` (карти немає на шині). Справжній зафіксований вивід `integrated` — у
`README.md`, §5.

Формат: `BDF runtime_status driver enable`.

| `runtime_status` | `driver` | що означає |
|---|---|---|
| `suspended` | `nvidia` | карта в low-power (D3cold) — це мета |
| `active` | `nvidia` | хтось тримає відкритою: `nvidia-smi`, PRIME-рендер, браузер |
| `active` | `i2c_nvidia_gpu` | SMBus-зондування не дає заснути — саме для цього є blacklist |
| `no-rp` | `none` | runtime PM не застосовується (пристрій вимкнено на рівні шини) |
| рядка немає | — | режим `integrated`, карти немає на шині |

Додаткові перевірки:

```sh
cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_status
cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_usage      # 0 = ніхто не тримає
cat /sys/bus/pci/devices/0000:01:00.0/d3cold_allowed
sudo cat /sys/kernel/debug/pci_pm_info 2>/dev/null | head      # якщо доступний
```

Якщо в `hybrid` карта не засинає — типові причини: відкритий `nvidia-smi`,
CUDA-контекст, `i2c_nvidia_gpu`, або `NVreg_DynamicPowerManagement=0x01` замало
для конкретної ревізії BIOS. `0x02` тут свідомо НЕ використовується: на Pascal у
цьому ноутбуці (BIOS V1.26) відомі проблеми з залиплим D3 і чорним екраном.
