# Root-port attach is the standing VFIO guest shape — and a completed FLR clears the clock latch

- **Date:** 2026-12-12 (measured; adoption executed)
- **Platform:** Fortress — host driver 595.112.07; the
  VFIO guest lane's standing launcher and its passed
  card (the Dell-VBIOS card of the pair; the shape was
  first verified on the sibling NVIDIA-VBIOS card).
- **Source record:** Q167 report, 2026-12-12
  (`q167-adopt-root-port-guest-shape-2026-12-12.md`).
  Filed in `docs/` as a completed test record (no
  F-number).

## Question

The guest's card attach had two shapes on record: the
legacy bare attach (the card filtered at a fixed guest
slot, no reset attribute in the witness chain) and a
root-port attach verified in a one-off lane — card
behind an emulated PCIe root port, witness chain showing
FLReset+. Should the root-port shape become the standing
shape, and does its headline side-effect reproduce on
the standing launcher: that a completed function-level
reset clears the clock latch the legacy shape imposed
(the "first-load rule" the fleet had been working
around)?

## Method

The standing guest launcher was edited in place (backup
kept; diff verified on-box): the four bare device lines
became the verified root-port block — an emulated root
port with the card's four functions behind it. One VFIO
window, two guest boots through the adopted launcher
itself (no per-lane copy): a verify boot (witness chain,
frozen-module freeze check, parity battery) and an FLR
boot running the earlier lane's battery verbatim —
300-iteration legs, cool-down before every leg, first
load / hot reload / post-FLR reload, verdicts read
against the in-boot control.

## Measured result

**The shape holds on the standing launcher.** Guest
discovers the card at its new address (0000:01:00.0);
witness chain reports the PCIe Express chain with
DevCap FLReset+ and the reset attribute present — the
exact inverse of the legacy shape's filtered chain.
Parity **37/37 on both boots**; the frozen insmod
contract holds (module hash and vermagic match). The
shape also holds on this window's card, which carries
the Dell VBIOS — the original verification was on the
NVIDIA-VBIOS sibling — so the shape is not a one-card
artifact.

**The FLR result reproduces exactly.** Hot reload
latched at SM median **1560 MHz** — the earlier lane's
latched median to the megahertz. After a completed FLR
(`reset` write, rc=0, device present, clean reload
behind it), the reload leg read **1605 MHz** — the
first-load regime, equal to the earlier lane's
first-load control and 45 MHz over the latched leg,
with the power envelope restored toward first-load
(109.4 W vs 114.0 first-load, 105.1 latched). No wedge,
no bad results on any leg.

## Verdict

**ADOPTED as the standing guest shape** (owner,
2026-12-12), and the **first-load rule is retired**: on
this shape a completed FLR clears the clock latch, so
the reload discipline no longer needs to treat the
first load as privileged. The runbook carries the shape
and the retirement, dated, with the evidence cited. The
guest was left down, exactly as found; the host closed
at its recorded baseline.
