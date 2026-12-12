# GSP fallback: no difference between the drivers — and the fn 72 payload question closes unanswered

- **Date:** 2026-12-12 (measured)
- **Platform:** Fortress guest lane — VFIO guest on the
  adopted root-port shape; arms: stock 580.178.04 vs the
  frozen nvdriver module (pin of record for this lane),
  both read first-hand in-guest.
- **Source record:** Q169 report, 2026-12-12
  (`q169-fn72-gsp-fallback-2026-12-12.md`), with its desk
  audit and capture report. Filed in `docs/` as a
  completed test record (no F-number).

## Question

Two related suspicions about nvdriver's GSP boot path
on TU104. (1) The tree's default GSP ABI selector reads
620 while the fleet runs the 580 stack — could a
firmware fallback or substitution at boot make
nvdriver's GSP-RM differ from stock's, and could that
bear on the known clock-residency difference? (2) The
first boot RPC (function 72, `GSP_SET_SYSTEM_INFO`)
carries a fixed host/PCI fact block; the source shows
nvdriver sending one field (the chipset-ID block) all-
zero where the surrounding fields are filled. Does
stock's wire payload differ?

## Method

Desk audit first (full source read at the pin: the RPC
definitions, the production encoder and send path, the
ABI/firmware selectors and their defaults), then a
runtime leg in one VFIO window: both arms booted on the
adopted guest shape with production defaults, boot logs
and the loaded GSP-RM firmware identity read first-hand.
For the payload, the three established capture branches
were attempted fresh on both arms: kprobe tracing of the
send symbol (two mechanisms), and a stopped-VM memory
scan with the previously validated parser, checked
against positive controls found in the same dumps.

## Measured result

**Fallback half — ANSWERED: no difference.** Both arms
booted the **identical GSP-RM firmware** (the 580.178.04
`gsp_tu10x.bin`, hash-identical). nvdriver's boot log
records its release selector at 0, so the ENOENT
substitution path (580.178.04 ⇄ 580.196.07) never fired.
This is exactly what the source predicts: the TU104
production path **hard-pins the R580 ABI and the
580.178.04 GSP-RM** regardless of the `gsp_abi=620`
default, which governs only a different bring-up path;
and no fall-back-to-CPU-RM path exists for Turing+ in
the tree at all (searched; the honest empty result is
part of the record). The GSP fallback default **cannot
account for the clock-residency gap**.

**Payload half — CLOSED-UNANSWERED.** No payload bytes
were captured on either arm, by any of the three
methods, so no field-by-field comparison exists and
none is claimed. The failure is structural, and it is
now the fourth successive negative across independent
methods: both drivers mark their GSP send symbols
NOTRACE, so the kprobe attach — the only enable that
exists for this path — is refused; and the stopped-VM
scan is defeated by init-queue element residency (the
fn 71/72/73 elements do not survive in guest RAM once
the GSP consumes them — the dumps are proven good by
their positive controls: other functions present in
both). The source-level suspect stands **neither
promoted nor cleared**: nvdriver does send the
chipset-ID block all-zero (a source fact), whether
stock's wire payload differs is unmeasured, and the
established capture routes cannot reach this payload.
One bound on its importance either way: the struct
carries **no clock, voltage, or pstate field**, so any
fn 72 bearing on the residency gap would be indirect.

## Verdict

**Half answered, half closed-unanswered — both
terminal.** The fallback suspicion is excluded by
runtime evidence, not just source reading. The payload
question is closed as unreachable by the established
methods; it should not be re-queued without a genuinely
new capture route.
