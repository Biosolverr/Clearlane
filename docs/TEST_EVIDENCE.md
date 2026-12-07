# Test evidence: what was run, where, and what is NOT proven

This page separates what the author observed directly from what a tester reported and from what is unverified.
It describes the **final contract line (single contract, policy engine, address normalisation)**. Results from
earlier deployments are not evidence for a later one.

## 1. Automated, run by the author
| Check | Result |
|---|---|
| `genvm-lint check` (linter 0.11.1rc2, SDK `v0.6.0-rc17`) | ok: contract `ClearLane`, 30 methods (11 view, 19 write) |
| Direct suite (`tests/direct`) | 276 passed |
| Direct fuzz | 100 random walks x 140 steps; every invariant held after every step; the walks reach SETTLED, REFUNDED, DISPUTED, HELD, UNMATCHED, CLEARED, rescreen resumes and split deadlocks |
| Mutation check | 27 deliberate bugs, all caught; 3 slipped through first and were closed by strengthening tests |
| gltest integration (`tests/integration`) | 41 passed, 3 skipped by design, on the local simulator `glsim` **with three sandbox workarounds** that are not in this repository (read-call method key, transaction value not handed to the contract, `genvm_datetime` not mirrored into `message.raw`) |
| Generated docs | regenerated and compared in a test |

**Not run:** the gltest suite on a real Studio; the CI workflow on GitHub; the balance and consensus-rate tests.

## 2. Manual run on Studio v0.123.x (hand-run by the tester; screenshots and transaction logs were shared with the author)
Policy: judge_timeout 300 s, challenge_window 600 s, response_window 120 s, dispute_deadline 900 s, 1 GEN deposit,
payments of 1 GEN, invoices of 10 GEN and 1.5 GEN. The contract had address normalisation and the policy engine.

| Payment | Scenario | Observed outcome (from `payment_info` logs / transaction logs) |
|---|---|---|
| `pay-1` | stalled RECEIVED, refund after `judge_timeout` | state 8, `refund` logged 333 s after receipt, 1 GEN returned to the payer (external message seen) |
| `pay-2` | stalled MATCHED, refund by timeout; refund attempt by a non-payer | `only payer` revert seen; later refund state 8; `committed_of(inv-1)` released |
| `pay-3` | full path to CLEARED, early refund, settle | `not refundable: use dispute` seen; `settle` SUCCESS with a 1 GEN external message to the beneficiary; log `settle` |
| `pay-4` | dispute decided for the payer | DISPUTED 325 s after CLEARED, REFUNDED with `dispute:2`; `deposit_info` 0; `totals` all zero |
| `pay-5` | dispute decided for the creditor | arbiter output `CREDITOR`, SETTLED with `dispute:1`, `consumed` = 1 GEN |
| `pay-6` | sanctions hold (payer on the watchlist) | HELD `flag:wl-1`, REFUNDED; a second refund reverted `not refundable: use dispute` |
| `pay-7` | no match, three retries | three logged `none` attempts, `match_attempts` 3, REFUNDED |
| `pay-8`, `pay-9` | invoice overflow | `pay-8` MATCHED to `inv-3`, `pay-9` UNMATCHED then REFUNDED; `inv-3` cancelled afterwards |
| `pay-10` | deadlock by time | `force_deadlock` 1037 s after `disputed_at` (>= 900), state 8, `consumed` 0.5 GEN, log `dispute:3`; `committed_of(inv-1)` grew by exactly 0.5 GEN |
| `pay-11` | rescreen | HELD `flag:wl-1` -> `rescreen:flag:wl-1` (list changed, still flagged) -> SCREENED (`rescreen`, after the entry was deactivated) -> REFUNDED |
| policy / admin | bounds, rotation, snapshot | `deposit_bps=99` reverted `out of bounds [100, 5000]`; `update_policy` by a non-admin reverted `only admin`; `accept_admin` by a non-pending account and a second `accept_admin` reverted `not the pending admin`; the old admin got `only admin` after rotation; `watchlist_version` 4 after the new admin added an entry; `policy_info` at version 3 (`judge_timeout` 99) after the rotation, while `pay-3` kept its version-2 snapshot |
| intake / setup | `no value attached`, `payer and beneficiary must differ`, identity and watchlist reads | reverts seen with the expected text; `identity_info`, `invoice_info`, `screen_info`, `totals`, `watchlist_version`, `policy_info` returned the expected values |

Both arbiter verdicts (PAYER and CREDITOR) were reached with real validator LLMs. The tester reported no failed or
undetermined judgment transaction; how often that would happen was not measured (see section 3). In transaction logs
a minority of validators typically show "cancelled after quorum", which is normal once a quorum agrees.

### Reported by the tester but not seen individually by the author
Expected-revert steps for which the author saw no log: early settle (`challenge window open`), early refund
(`judge timeout not reached` was tested for `pay-1` only by a refund that came after the timeout), `open_dispute`
by a non-payer and with a wrong deposit, `decide` inside the response window, `submit_evidence` by a non-party,
`force_deadlock` early and repeated, `rescreen` without a list change, `deactivate_watchlist_entry` by a
non-admin and twice, `cancel_invoice` by the wrong account. They are covered by the direct and integration suites.

## 3. Not proven anywhere
* **Live consensus rejection rate.** Strict token equality means a dissenting validator leaves a judgment without
  effect. No rate was measured (`tests/integration/test_consensus_rate.py` exists for that).
* **Balance reconciliation.** Payouts were observed as external `finalized` messages with the right recipient and
  amount; balance deltas and "contract balance = escrow + deposits" were not independently reconciled.
* **Failure of an `emit_transfer`** (a recipient that cannot receive value) is covered neither by code nor by a test.
* **Fee budgets** for the LLM-judging writes beyond what Studio's own estimator chose; whether `feeValue` is
  accounted apart from the message value.
* **Whether Studio matches mock keys by prompt substring** (needed by the gltest suite).
* **`genvm_datetime` semantics** on a real node (the contract reads `message.raw['datetime']`).
* Security properties against a determined adversary or a malicious validator majority: no audit has been done.

## 4. Reproducing
`make check` (lint, docs, direct suite), `make mutation`, `gltest tests/integration -v -s` against your Studio,
and `docs/MANUAL_RUNBOOK.md` on your own deployment. Results on one deployment do not carry over to another.
