# a715-72g-power-tuning

**English** · [Українська](README.ua.md) ·
![build-deb](https://github.com/YuriiBishchuk/a715-72g-power-tuning/actions/workflows/build-deb.yml/badge.svg)

Event-driven CPU power profile for the **Acer Aspire A715-72G** — Intel Core
i7-8750H (Coffee Lake-H), Pop!_OS 24.04, kernel 7.2.15-76070215-generic.

There is **no polling loop anywhere**. The state is rewritten by three stock
mechanisms of this distribution: a `Type=oneshot` unit at boot, a udev rule on
the `change` event of the `ACAD` power supply, and a `system-sleep` hook that
re-triggers that same uevent after resume. A fourth, optional path is a D-Bus
watcher for power-profile switches.

It keeps **Core −175 mV / Cache −125 mV** and **PL1 = 32 W on AC / 15 W on
battery**, while **Turbo up to 4.1 GHz for 1–2 threads on AC** stays available
and no stock thermal protection is switched off.

The honest limit, stated up front: **on battery there is no Turbo, and not
because of this scheme.** Removing AC makes the platform itself clamp the
ceiling to `2200000 kHz` and set `no_turbo=1`; the kernel logs `Turbo disabled by
BIOS or unavailable on processor`, and writing `0` to `no_turbo` returns `EPERM`.
Measured on 2026-12-18 during a physical AC pull.

## What it writes

| Power state | Profile | PL1 | EPP | scaling_max_freq | no_turbo |
|---|---|---|---|---|---|
| AC | `balanced` | 32 W | `balance_performance` | 4100000 | 0 |
| AC | `performance` | 45 W | `balance_performance` † | 4100000 | 0 |
| AC | `power-saver` | 15 W | `balance_power` | 4100000 | 0 |
| Battery | any | 15 W | `balance_power` | 4100000 ‡ | 0 ‡ |
| Battery + live dGPU | any | 15 W | `balance_power` | 4100000 ‡ | 0 ‡ |

† `system76-power profile performance` sets `scaling_governor=performance`, and
the kernel then refuses writes to `energy_performance_preference`. The script
reads the governor first, skips the write, and logs one short line instead of 12
warnings. The other three axes of that row are applied normally.

‡ Requested, not achievable — see the limit above.

![What the shipped script asks for, per event](docs/img/decision-flow.svg)

## Measured on real hardware

| Check | Result |
|---|---|
| `branch-test.sh` decision branches, no root | 8/8 PASS |
| PL1 attribution at 32 W under 10–15 min load, no guard process | 446 × 2 s and 4932 × 20 ms samples, `constraint_0_power_limit_uw = 32000000` everywhere, 0 transitions |
| Physical AC → battery → AC | 39 608 × 20 ms samples, exactly two transitions, event→PL1 latency **0.644 s** on discharge, **0.430 s** on charge |
| Three real S3 cycles | `post suspend -> udevadm trigger ACAD`, full `done (…)`, fresh `CPU_OUT_OF_SPEC` in the same second |
| 30 min all-core load at PL1 32 W | 952 samples, 31.3 W mean, 95.0 °C peak, 3.20 GHz mean, 0 kernel/WHEA/i915 events |
| Package build on Ubuntu 24.04 | `dpkg-buildpackage -us -uc -b` rc=0, both packages; `lintian --fail-on error` rc=0 (5 warnings, none silenced) |
| CI | green on `a298ace`, run `50370937203`, 62 s |

![32 minutes of sustained all-core load at PL1 = 32 W](docs/img/a7-sustained-load.svg)

### The undervolt, and why `wrmsr -p 0 0x150 0` is not a rollback

`rdmsr -p 0 0x150` returns `0x0` on this SKU **always**, before and after a write,
so the read-back proves nothing. Power at a pinned 2.0 GHz is the only honest
readback here, and two runs with different phase orders agree on one law: bit 63
of the OC-mailbox MSR is write-enable, so a word with bit 63 clear is not a
command at all.

![CPU undervolt: package power at a pinned 2.0 GHz](docs/img/undervolt-power.svg)

![Same runs, package temperature instead of power](docs/img/undervolt-temp.svg)

`uvcheck2` measured the bare-zero phase `Z` **after** the explicit-zero phase, so
`Z` reads stock (18.95 W against 19.05 W). `uvcheck3` measured `Z` **after** the
undervolt, so `Z` reads undervolted (12.00 W against 12.06 W). The two runs do not
contradict each other: in neither case did the bare zero word change anything.
Rollback has to write explicit `offset=0` per plane.

Measured effect of Core −175 / Cache −125 at the pinned frequency:
**12.14 W → 18.89 W** (−35.7 %) and **62.41 °C → 69.25 °C** (−9.9 %), means over
the repeated phases `U`/`U2` and `E`/`E2` of both runs.

## Install

The `.deb` below is a CI build attached to the
[v1.0.0 release](https://github.com/YuriiBishchuk/a715-72g-power-tuning/releases/tag/v1.0.0)
(md5 `3f7b1bc4ea9ecf0f9a45cdce5268f0dc`).

```sh
sudo apt-get install -y --no-install-recommends \
  -o Dpkg::Options::=--force-confold ./a715-72g-power-tuning_1.0.0_all.deb
# or build it:
dpkg-buildpackage -us -uc -b
```

Both flags come from actually running this install on the target machine rather
than from caution, and both matter on a host that got the files by hand first:

- `--no-install-recommends`: the package has `Recommends: a715-72g-nvidia-tuning
  (= 1.0.0)`, and a plain `sudo apt install ./…deb` with the default
  `APT::Install-Recommends` pulls it in. In `integrated` mode that package is
  not needed: the dGPU is off the PCI bus and the iGPU undervolt planes are
  disabled (`IGPU_MSR=0`).
- `--force-confold`: if `/etc/a715-power/config.env` was placed manually, dpkg
  has no conffile record for it and treats it as "a file on system created by
  you or by a script", so it asks `*** config.env (Y/I/N/O/D/Z) [default=N] ?`.
  `DEBIAN_FRONTEND=noninteractive` does **not** suppress that question, so the
  install hangs forever in a non-interactive session (ssh, CI, script). With
  `--force-confold` dpkg says `Using current old file as you requested` and
  leaves the maintainer's copy next to it as `config.env.dpkg-dist`; none of the
  configured values change (the md5 of `config.env` is identical before and
  after).

The package ships `/etc/a715-power/config.env` as a conffile and enables
`a715-cpu-tune.service`. It deliberately does **not** auto-enable
`a715-profile-watch.service`: that unit is opt-in, because it is the only
long-lived process in the design (~2.8 MB RSS, ~9 ms CPU for its whole life).

## Use

```sh
a715-power-status                      # state vs targets, works without root
sudo systemctl restart a715-cpu-tune   # re-read config and apply
sh /usr/lib/a715-power/a715-cpu-tune --dry-run    # what it would do, no writes
sudo touch /etc/a715-power/disable     # instant kill-switch
sudo rm /etc/a715-power/disable        # back on
journalctl -t a715-cpu-tune --since=-1h
sudo systemctl enable --now a715-profile-watch.service
```

## Known limitations

* Battery Turbo is unavailable at the platform level, not by our choice.
* `MSR 0x150` is volatile: it is lost on reboot, S4/S5 and (ideally) s2idle —
  hence the sleep hook rather than a one-shot at boot.
* The undervolt cannot be read back; it is confirmed by watts only.
* Profile switching is handled only if you enable the watcher; otherwise a
  `system76-power` profile change rewrites the frequency ceiling and you have to
  restart `a715-cpu-tune`.
* `TCC offset` is read but not written: bit 31 of MSR `0x1A2` is
  `TCC Offset Written Lock`, set by firmware.
* Graphics mode switching (`integrated`/`hybrid`/`nvidia`) is out of scope: it
  needs a reboot, and a reboot drops the undervolt. The companion
  `a715-72g-nvidia-tuning` package holds the two `modprobe.d` files; see
  [README.nvidia.md](README.nvidia.md).

## Rollback

```sh
sudo systemctl disable --now a715-cpu-tune.service a715-profile-watch.service
sudo /usr/lib/a715-power/a715-thermald-rapl restore && sudo systemctl restart thermald
for p in 0 1 2 4; do sudo wrmsr -p 0 0x150 $(printf '0x80000%x1100000000' $p); done
```

The exact, complete sequence — including the file list and the expected
read-back state — is in [README.ua.md](README.ua.md), section 8.

## Repository layout

The tree is an FHS mirror, so `debian/rules` only copies it into `debian/tmp`:

```
etc/a715-power/config.env        all tunables, one file
etc/modprobe.d/a715-nvidia-*.conf
usr/lib/a715-power/a715-cpu-tune      the script (also /usr/bin/a715-power-status)
usr/lib/a715-power/a715-profile-watch D-Bus watcher, opt-in
usr/lib/a715-power/a715-thermald-rapl strip|restore|status for thermald's RAPL cdev
usr/lib/systemd/system/*.service, usr/lib/systemd/system-sleep/, usr/lib/udev/rules.d/
tools/check-text.py              text gate (look-alike and CJK detection)
tools/branch-test.sh             decision branches, dry-run, no root
tools/make-charts.py             regenerates docs/img/*.svg from the measured CSVs
docs/img/*.svg                   the figures above
```

Every number in the figures is computed by `tools/make-charts.py` from the CSVs,
so a caption cannot drift away from its curve; the only non-measured image is the
schematic, and it is labelled as one. Those CSVs are raw dumps from the test
machine and are not committed (`.gitignore` drops `*.csv`, `*.log`, `*.out`);
regenerate the figures with `python3 tools/make-charts.py --data <dir-with-csv>`.

The full measurement protocol, the reasoning behind each choice and the raw
numbers are in **[README.ua.md](README.ua.md)** (Ukrainian).

## License

MIT — see `LICENSE` and `debian/copyright`. The WOL action shape and the udev
rule are inspired by `system76-driver` (`actions.py`), but the code was written
from scratch.
