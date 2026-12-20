# The RTX 4000's firmware, read out: the 125 W ceiling is real and identical on both drivers — and the three cards in the box are not firmware-identical

- **Date:** 2026-12-10 (measured)
- **Platform:** Fortress host — 2× Xeon E5-2660 v2,
  128 GB DDR3-1333; three Quadro RTX 4000 (TU104, sm_75,
  8192 MiB), host driver 595.112.07 for the NVML legs;
  the flash read ran in a maintenance window with the
  driver unloaded and the display migrated to the iGPU.
- **Source records:** Q140 VBIOS dump/decode
  (`q140-vbios-dump-decode-2026-12-10.md`), Q142
  flash-read window
  (`q142-flash-read-window-2026-12-10.md`), Q143
  flash-decode completion
  (`q143-flash-decode-completion-2026-12-10.md`), all
  2026-12-10. Filed in `docs/` as a completed test record
  (no F-number). Firmware images stay local; this record
  carries hashes and decoded fields only.

## Question

The nvdriver-vs-stock clock story kept pointing at power:
nvdriver throttles at ~110 W while stock rides ~120 W.
Is the board's power limit a driver-side policy that
could be raised — and what exactly is in the card's
firmware?

## Measured result

**The ceiling is firmware, and it is identical on both
drivers.** The enforced ceiling reads 125 W under both
nvdriver and stock, and the limit triple is
**default == maximum == 125 W**: there is zero
driver-level headroom on this card — no driver write can
raise the enforced limit past 125 W. nvdriver's
throttle-limited ~110 W sits 15 W *below* the limit,
matching the firmware-policy residency line of record;
stock rides the ~120 W its own residency shows. The
"power limit is a driver-side policy that could be
raised" hypothesis is exonerated out of existence.

**The flash image is 1 MiB-class, not 512 KiB.** A full
read-only dump taken in the maintenance window (the
vendor tool refuses with the driver loaded — a refusal
that stopped an earlier lane at the fence, recorded as
such) yields 1,047,040 bytes, sha256-pinned in the fleet
record. A read-only cross-check through the VFIO guest's
PCIe ROM BAR returned a byte-identical image (hash
match), and the sysfs chain dump (130,048 bytes, also
sha-pinned) is its prefix.

**The stored power triple, in both banks:**
**100,000 / 125,000 / 125,000 mW** (default / min / max) —
the same 125,000 mW the NVML probes read, consistent
across the image's two banks. The neighbouring delivery
records tell the rest of the story: the PCIe slot record
carries 63,000 mW and the aux connector record 167,000 mW
(~230 W of connector budget) — the 125 W stored maximum
is a SKU policy choice on this card, not a delivery
limit. One structural claim from the shared research did
**not** survive contact with this card: an exhaustive
digest search over the complete image finds no
signed-digest list (zero hits); the record carries the
full structural inventory of what the image actually
contains instead.

**The three cards in the box are not one firmware.** The
bench card carries VBIOS 90.04.87.00.01 (NVIDIA
subsystem); the other two carry 90.04.99.00.02 (Dell
subsystem). Any firmware-adjacent claim from this program
is therefore per-card until re-read. And one negative
that matters for the driver program: **the VBIOS contains
no GSP-RM firmware image** — on TU104 the GSP-RM ships
with the driver, not the card.

## Verdict

**Board power limit: EXONERATED** as an explanation for
the driver gap, and **CLOSED** as a lever — the ceiling
is firmware-stored, both drivers enforce the same 125 W,
and the open-source driver throttles below it for its
own policy reasons (the subject of the FP16 attribution
record). The firmware itself is fully characterized at
the level the program needed: image size, hash, power
tables, delivery budget, per-card versions. Writing to
the flash is a different question, parked by the owner;
nothing here was written.

## Later record (2026-12-11) — the romfile delivery route is not faithful (Q144)

A guest probe set out to test whether the GSP's enforced
budget is derived from the stored table, by delivering an
edited VBIOS image via QEMU's `romfile=` argument. It
stopped at its control gate: on both control boots the guest
driver reported the physical card's own VBIOS
(90.04.87.00.01), not the romfile's (90.04.99.00.02), and
its residency numbers reproduced the standing record
(stock 1545 MHz / ~119 W / 0x4 share 0.09; nvdriver
1485 MHz / ~110 W / 0x4 share 0.95; parity 37/37 both
boots). Verdict: **on this guest shape, vfio-pci romfile
does not control the VBIOS the guest NVIDIA driver
consumes** — the route is proven unfaithful, and the
evidence does not separate whether QEMU/vfio served the
physical ROM despite the argument or the driver read flash
by another path. No derivation verdict was issued; the
edited images were never booted and are not published; no
flash write occurred. The table itself stands as recorded
above: both slots carry the identical 100,000 / 125,000 /
125,000 mW triple. Whether the enforced budget is derived
from that table at init remains open; the remaining route
(a flash write) is parked by the owner.
