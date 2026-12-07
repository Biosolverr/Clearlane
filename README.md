[README.md](https://github.com/user-attachments/files/35970473/README.md)
# ClearLane

A payment settlement pipeline written as **one GenLayer Intelligent Contract** (GenVM v0.4, Studio v0.123).
A payer escrows funds for a **designated beneficiary**; both parties are screened against a watchlist by LLM
consensus; the payment is matched to one of the beneficiary's invoices; after a challenge window it settles. The
payer can instead refund (when allowed) or open a dispute that an LLM arbiter decides. The LLM never moves money:
it proposes one token from a fixed whitelist, validators re-check it, and deterministic code does the rest.

> **Status: prototype, not audited. Do not use with real funds.** It was built and tested for a hackathon-style
> review. Read [What is and is not proven](#what-is-and-is-not-proven) before relying on any claim here.

## What it guarantees (and what that rests on)
* Funds can only go to the payer or to the beneficiary the payer designated. No role (admin, relayer, arbiter,
  validator output) can route them elsewhere. Asserted by tests and by a fuzz invariant.
* Money and accounting change in the same transaction as the verdict that triggers them (single contract).
* Every stall has a deterministic exit: refund after a timeout, a forced deadlock exit, bounded retries.
* Policy (windows, deposit, deadlock split) is versioned, bounded, and snapshotted into every payment.

## What it does not do
No KYC (a new address starts clean), no protection against a persuasive evidence text steering an LLM verdict
beyond the bounds above, no notifications or events (a payment carries an on-chain `log` instead), only the
payer can open a dispute, and the watchlist is a trusted admin feed. The full list is in
[`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md).

## Flow
```
register_identity -> create_invoice -> register_payment (escrow)
 -> screen_originator -> match -> screen_beneficiary -> [challenge window] -> settle
        \-> HELD -> rescreen / claim_refund            \-> open_dispute -> submit_evidence -> decide
```
State machine, roles, money flows and invariants: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
Every method with its reverts: [`docs/API.md`](docs/API.md) (generated from the code).

## Quick start
```
pip install -r requirements-dev.txt
make check              # AST lint + schema, generated docs, the direct test suite
```
The first run downloads the GenVM SDK (~300 MB) from GitHub releases. Details, the gltest suite and the mutation
check: [`docs/TESTING.md`](docs/TESTING.md). Deploying to Studio (file header, fees, units):
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md). Hand-testing every method:
[`docs/MANUAL_RUNBOOK.md`](docs/MANUAL_RUNBOOK.md).

## What is and is not proven
Short version; the evidence table is in [`docs/TEST_EVIDENCE.md`](docs/TEST_EVIDENCE.md).

| | Result |
|---|---|
| Lint + SDK validation (`genvm-lint`) | passed (30 methods) |
| Direct suite incl. 100 fuzz walks | 276 tests passed |
| Mutation check | 27 deliberate bugs, all caught (3 initially slipped through; the tests were strengthened) |
| gltest integration | 41 passed on the local simulator `glsim` with sandbox workarounds; **never run on a real Studio** |
| Manual run of the scenarios on Studio v0.123.x | done by hand: settlement, timeout refunds, disputes decided both ways, sanctions hold, match retries, invoice overflow, deadlock by time, rescreen, policy and admin rotation (see the evidence table) |
| CI workflow (`.github/workflows/ci.yml`) | written, **never run** |

**Not proven:** the live rate at which real validators reject a judgment (strict token equality is the safe choice
but can leave a judgment without effect, and calls are retryable), balance reconciliation of payouts, the failure
case of a payout transfer, fee budgets beyond what Studio estimated, whether Studio matches mock keys by
substring (the gltest suite assumes it), and anything against a malicious validator majority. No audit.

## Things worth knowing before you run it
* **Units.** Contract amounts are wei. In the Studio UI the payable *Value* field took whole GEN while numeric
  argument fields take integers only (an invoice of 10 GEN is typed as `10000000000000000000`).
* **Watchlist first.** With an empty watchlist every screening ends HELD (`no_watchlist`) by design.
* **Policy before payments.** Each payment snapshots the policy at registration. The default windows are days
  (24 h / 3 d / 24 h / 7 d); the runbook sets minutes via `update_policy` so every scenario can be run by hand.
* **Studio quirks** (UI "Internal error", fee refunds on finalization, payouts on finalization) are listed in
  `docs/DEPLOYMENT.md`.
* **A deployed contract is immutable.** After any contract change, redeploy and re-run all scenarios on the new
  address; results from an earlier deployment are not evidence for the new one.

## Repository layout
```
contracts/clearlane.py      the contract (the only deployable file)
tests/direct/               direct-mode suite: scenarios, attacks, schema, fuzz, docs-in-sync
tests/integration/          gltest suite for Studio/localnet (mock validators, virtual clock, fee presets)
scripts/gen_docs.py         generates docs/API.md and docs/POLICY.md from the contract
scripts/mutation_check.py   breaks the contract on purpose; the tests must notice
docs/                       architecture, threat model, API, policy, deployment, testing, runbook, evidence, review log
SECURITY.md  CONTRIBUTING.md  CHANGELOG.md  LICENSE (MIT)  Makefile  requirements-dev.txt
```

## License
MIT, see [`LICENSE`](LICENSE). The copyright holder line says "ClearLane contributors": change it to the real
owner before publishing.
