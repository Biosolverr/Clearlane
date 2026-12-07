# Threat model

Scope: `contracts/clearlane.py`. Status: **not audited**; do not use with real funds.

## Assets and trust
* Escrowed payments and dispute deposits held by the contract.
* **Trusted:** the admin to supply an honest watchlist and sane policy (bounded, see below); the GenLayer
  platform (consensus, `emit_transfer` semantics, transaction datetime); a majority of validators to run the
  LLM judgments honestly.
* **Not trusted:** payers, creditors, relayers, text in remittances/names/evidence, individual LLM answers.

## What each party can and cannot do
| Actor | Can | Cannot |
|---|---|---|
| anyone | call permissionless steps, pay any registered beneficiary | change the outcome in their favour; be paid unless a payer/beneficiary of that payment |
| payer | choose the beneficiary, refund (when allowed), dispute, retry a failed match | refund a CLEARED payment, dispute for less/more than the exact deposit, dispute after the window |
| creditor | create/cancel (uncommitted) invoices, answer disputes | receive funds for a payment that designated someone else |
| admin | add/remove watchlist entries, change policy for **future** payments inside hard bounds, rotate admin | move funds, alter payments in flight, set windows below 60 s |
| validators | judge | be trusted by the contract: results are whitelisted tokens and re-validated by other validators |

## Holes found and fixed (each has a test; see `REVIEW_LOG.md` for the history)
| Hole | Fix | Where tested |
|---|---|---|
| Invoice-reference squatting (same ref, other creditor, LLM credits the attacker) | the payer designates the beneficiary; candidates are only that beneficiary's invoices | `test_adversarial::test_invoice_reference_squatting_*` |
| Candidate-window DoS by invoice spam | invoices indexed per creditor | `test_adversarial::test_invoice_spam_*` |
| Free dispute griefing (flat tiny deposit) | deposit = max(min_deposit, bps of the payment), exact | `test_dispute`, `test_review_fixes` |
| Engineered deadlock gave a ~free full refund | DEADLOCK splits the payment, deposit to the creditor | `test_dispute`, `test_adversarial` |
| DEADLOCK released the whole invoice amount (creditor paid 150%) | `consumed` accounting + ledger invariant | `test_review_fixes::test_d1_*`, fuzz |
| Host clock instead of the transaction datetime | `gl.message.raw['datetime']` | `test_review_fixes::test_s1_*` |
| Same-address identity rename dodging screening | identity immutable per address, per-version screening cache | `test_pipeline` |
| Payment stuck in HELD after a false positive | `rescreen` after a list change; refund always possible | `test_review_fixes::test_s3_*` |
| Watchlist cap counted dead entries (blocked new sanctions) | cap on active entries, swap-remove | `test_review_fixes::test_s4_*` |
| One transient LLM failure made UNMATCHED terminal | party-only retry, 3 attempts | `test_review_fixes::test_d5_*` |
| Address in any spelling but one missed the identity (found live in Studio) | `_akey` normalisation, `string` parameters | `test_addresses` |
| Policy change affecting payments in flight | per-payment policy snapshot | `test_review_fixes::test_policy_*` |
| Settle and dispute both allowed at the boundary second | settle strictly after, dispute inclusive | `test_pipeline` |
| Self-payment, dead `currency` label, dedup key blocking recurring payments | rejected / removed | `test_basics` |

## Residual risks (open or accepted)
1. **Sybil / no KYC.** Identity binding stops renaming one address, not creating another. A sanctioned party
   with a fresh address starts clean. Needs an external identity oracle.
2. **LLM judgment risk.** Persuasive evidence or remittance text can still steer a verdict. Damage is bounded
   (whitelisted tokens, exact deposit, deadlock split, party-only retries) but not removed. Real validators
   disagree sometimes; strict token equality means a dissenting validator leaves a judgment without effect.
3. **Default judgment.** The creditor is not notified of a dispute (no events); an absent creditor can lose.
   Only the payer can open a dispute.
4. **Admin power.** The admin can add watchlist entries that HOLD arbitrary identities (they can still refund)
   and tune future policy inside bounds; a lost or compromised admin key freezes or abuses the watchlist.
   Rotation is two-step (`propose_admin` / `accept_admin`).
5. **Sanctioned payers are refunded** (HELD refunds are immediate): a policy choice that may not suit a regulated deployment.
6. **Payout semantics.** State becomes SETTLED/REFUNDED before the `emit_transfer` message is applied. If a
   transfer cannot be applied (for example a recipient that cannot receive value) neither the code nor the tests
   cover it. Recipients are assumed to be ordinary accounts. Payouts were observed as external messages in
   Studio, but balance deltas were not reconciled.
7. **DEADLOCK 50/50.** An honest payer loses half on an innocent deadlock; the knob is `deadlock_payer_bps`.
8. **Resource limits.** `screens` grows by one record per screened address; the matcher sees a creditor's
   newest 200 invoices and at most 20 candidates; a watchlist holds at most 50 active entries.
9. **Unverified platform assumptions.** `message.raw['datetime']` semantics on the live network, fee
   accounting for `feeValue`, and the live consensus rejection rate were not independently confirmed.
