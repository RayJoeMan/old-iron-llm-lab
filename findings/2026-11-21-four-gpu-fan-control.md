# Four GPUs in one Z820 — and their blowers are settable headless, via a dedicated Xorg on :99 (F-103)

- **Date:** 2026-11-21 (verified in production use)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  fingerprint in force: HP Z820, native Ubuntu host, **four
  GPUs co-resident**: RTX 4000 @05:00.0 (node 0) · M4000
  @06:00.0 (node 0) · RTX 4000 @41:00.0 (node 1) · RTX 4000
  @42:00.0 (node 1); the fourth card is powered from an
  external PSU kit. (The repo platform page predates the
  four-card state and the native-Ubuntu move; a platform-page
  update is owed alongside this entry.)
- **Source record:** Fortress fan-control note, 2026-11-21
  (fleet TOOLS record) + fan-curve daemon report,
  2026-11-21 (`fortress-fan-curve-2026-11-21.md`).

## Question

Two practical questions for a headless multi-GPU workstation:
(1) will four mixed-generation cards (Maxwell + 3× Turing)
coexist and work simultaneously in one Z820, and (2) can
their fan speeds be controlled at all on a box with no
desktop session — the stock curve was letting loaded cards
sit in the thermal-throttle zone.

## Method

Coexistence was established by production use, not a bench:
through the 2026-11-21/22 period all four cards carried
simultaneous production serves (three vision-reader lanes on
the RTX 4000s, the VERIFY checker on the M4000 at 99–100%
utilization) — recorded independently in the 2026-11-22
Qwen3-Coder tryout report, whose GPU leg was declined
precisely because no card was genuinely free.

Fan control: a dedicated Xorg server on display :99, built
with `nvidia-xconfig --allow-empty-initial-configuration
--cool-bits=4 --enable-all-gpus` into a separate config
(`/etc/X11/xorg-fancontrol.conf`; the system xorg.conf is
untouched), then `nvidia-settings` assignments against that
display. Two gotchas are part of the result, both measured:
the settings call must run **as root**, and `WAYLAND_DISPLAY`
must be unset — as a regular user the call silently falls
back to an NVML/"wayland-0" path where `[gpu:N]` targets do
not resolve: queries appear to work, assignments fail with
"No targets match." Settings live with the :99 Xorg
process: if X dies, the fans revert to the stock curve.

The fixed-100% setting was then replaced the same day by a
temperature-ramping curve daemon (piecewise-linear:
≤55 °C → 45%, 65 → 65%, 72 → 85%, ≥78 → 100%; per-card,
polled every 20 s, control state re-asserted every cycle),
running as two systemd units (`xorg-fancontrol.service` +
`gpu-fan-curve.service`, both enabled, Restart=always) —
reboot-surviving, no login session involved.

## Measured result

- **Before any control** (stock curve, loaded): the three
  burn cards at **85 / 82 / 85 °C, two of them
  thermal-throttling**.
- **Fixed 100% fans:** **74 / 67 / 76 °C, all
  un-throttled, within ~75 s.**
- **Curve daemon (steady state):** loaded cards held in the
  **69–74 °C band** at 79–90% fan instead of a flat 100%;
  throttle reasons 0x0 on both burn cards sampled; an idle
  card spun down 100% → 45% as designed. The transition
  between control regimes took **~1.97 s** and the running
  production lanes advanced through it untouched.
- Failure modes are engineered, not hoped away: daemon death
  → systemd restart in 5 s, cards hold last set speeds; Xorg
  death → its unit restarts it in 2 s, the daemon's failed
  applies are logged, and control is re-asserted on every
  card within one 20 s cycle of X returning.
- One cosmetic note kept on the record: the M4000 reports
  46% against a 45% target — its fan controller quantizes
  1 pt above the set value; applies return success.

## Verdict

**VERIFIED IN PRODUCTION** (2026-11-21): four mixed cards
coexist and serve simultaneously in the Z820, and headless
fan control works — the recipe is a dedicated Xorg on :99
with cool-bits=4, root `nvidia-settings` calls with
`WAYLAND_DISPLAY` unset, wrapped in systemd units so the
control survives reboots. Thermal throttling under load is
closed as an operational problem: 85 °C throttling → a
69–74 °C un-throttled band.
