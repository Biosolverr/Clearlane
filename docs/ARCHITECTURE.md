# Architecture

ClearLane is **one** GenLayer Intelligent Contract (`contracts/clearlane.py`, GenVM v0.4). It escrows a payment,
screens both parties against a watchlist, matches the payment to one of the beneficiary's invoices, waits out a
challenge window and then pays out; a disputed payment goes to an LLM arbiter. The LLM never moves money: it
proposes one token from a fixed whitelist and deterministic code does the rest.

## Why one contract
The first draft had six (vault, registry, matcher, screen, gate, arbiter). On GenLayer a write to another
contract is an asynchronous message, so every verdict reached the vault as a separate, later transaction:
stale verdicts, idempotency guards, sender checks, and a window between "verdict" and "apply". In one contract
the verdict, the state check and the money/accounting change are the **same transaction**. The gate only forwarded
a call, and the registry's data had to be re-read by the vault on every step. See `REVIEW_LOG.md`.

## Roles
| Role | Who | Can |
|---|---|---|
| admin | deployer; rotates with `propose_admin` / `accept_admin` | watchlist entries, policy (inside hard bounds). **Cannot move funds.** |
| payer | any address with a registered identity | pays, refunds (own payment), opens disputes, submits evidence |
| beneficiary / creditor | any address with a registered identity, **designated by the payer** | creates/cancels invoices, submits evidence, may retry a failed match |
| relayer | anyone | calls the permissionless steps: `screen_*`, `match` (first attempt), `rescreen`, `settle`, `decide`, `force_deadlock` |

## Payment state machine
```mermaid
stateDiagram-v2
    [*] --> RECEIVED: register_payment (escrow)
    RECEIVED --> SCREENED: screen_originator (CLEAR)
    RECEIVED --> HELD: screen_originator (FLAG / UNCLEAR / no watchlist)
    SCREENED --> MATCHED: match (token = a candidate invoice)
    SCREENED --> UNMATCHED: match (NONE / no candidates)
    UNMATCHED --> MATCHED: match (party only, max 3 attempts total)
    MATCHED --> CLEARED: screen_beneficiary (CLEAR)
    MATCHED --> HELD: screen_beneficiary (FLAG / UNCLEAR)
    HELD --> SCREENED: rescreen (payer hold, list changed, now CLEAR)
    HELD --> CLEARED: rescreen (beneficiary hold, list changed, now CLEAR)
    CLEARED --> SETTLED: settle (strictly after challenge_window)
    CLEARED --> DISPUTED: open_dispute (payer, exact deposit, within the window)
    DISPUTED --> SETTLED: decide = CREDITOR
    DISPUTED --> REFUNDED: decide = PAYER / 3x unclear / force_deadlock
    HELD --> REFUNDED: claim_refund (at once)
    UNMATCHED --> REFUNDED: claim_refund (at once)
    RECEIVED --> REFUNDED: claim_refund (after judge_timeout)
    SCREENED --> REFUNDED: claim_refund (after judge_timeout)
    MATCHED --> REFUNDED: claim_refund (after judge_timeout)
    SETTLED --> [*]
    REFUNDED --> [*]
```
State ids in `payment_info.state`: 0 RECEIVED, 1 SCREENED, 2 UNMATCHED, 3 MATCHED, 4 HELD, 5 CLEARED,
6 DISPUTED, 7 SETTLED, 8 REFUNDED. SETTLED and REFUNDED are final (the fuzz suite asserts it).
**CLEARED is never refundable**; the payer's remedy there is the dispute. The creditor's guarantee therefore
starts at CLEARED, and before that the creditor can freeze the payer's refund right at any time by calling
`screen_beneficiary` (it is permissionless). Deliver goods only after CLEARED.

Every payment carries an on-chain audit trail: `log` = `[[state, tx time, note], ...]` in `payment_info`.

## Where the money goes
| Event | Payer receives | Beneficiary receives |
|---|---|---|
| `settle` | - | the payment |
| `claim_refund` | the payment | - |
| dispute: PAYER | payment + deposit | - |
| dispute: CREDITOR | - | payment + deposit |
| dispute: DEADLOCK (3 unclear rounds, or `force_deadlock`) | `deadlock_payer_bps` share of the payment | the rest + the deposit |

No other address is ever paid. Value leaves the contract as an external message (`emit_transfer`) that GenLayer
applies on **finalization**; state is updated first (state-first), the deposit is zeroed before value leaves.

## Accounting
`committed[invoice]` = amount of live matched payments + the part the creditor has actually **consumed**.
A payment records `consumed`: the settled amount, or the creditor's share of a DEADLOCK split, or 0 when
refunded. Only refunded value reopens an invoice. (The first version released the whole amount after a
50/50 deadlock, which let a creditor be paid 150% of an invoice; `consumed` and the per-address ledger
invariant in the fuzz suite exist because of it.)

## Consensus design
Three judgments use `gl.vm.run_nondet(leader_fn, validator_fn)`:
| Judgment | Prompt role | Whitelisted token |
|---|---|---|
| `match` | payment-matching engine | one of the beneficiary's candidate invoice ids, or `NONE` |
| `screen_*` | sanctions screening engine | `CLEAR`, `FLAG:<existing watchlist id>`, `UNCLEAR` |
| `decide` | dispute arbitrator | `PAYER`, `CREDITOR`, `NONE` |

The leader asks the LLM and normalises the answer to a token (first non-empty line; anything not on the whitelist
becomes `NONE`/`UNCLEAR`). A validator re-runs the same judgment itself and compares the token for **strict
equality**; it never trusts the leader. Free text from users (remittance, names, evidence) is sent as
`UNTRUSTED` data. Strict equality is the safe choice but means one dissenting validator leaves a judgment
transaction without effect; judgment calls are idempotent and permissionless, so retrying is the intended remedy
(the live rejection rate is unmeasured, see `TEST_EVIDENCE.md`).

If consensus never completes the transaction leaves no trace (it cannot be caught inside the contract), so every
stall has a deterministic time-based exit: `claim_refund` after `judge_timeout`, `force_deadlock` after
`dispute_deadline`, and bounded `match` retries.

## Identity and screening
An address has one immutable identity (name, country) used for screening. Screening verdicts are cached per
(address, watchlist version): FLAG and UNCLEAR are sticky until the list changes, an empty list never clears
(HELD `no_watchlist`), and `rescreen` re-judges a HELD payment once the list version has changed since the
hold. A flagged address cannot rename itself, but **a new address starts clean** (no KYC oracle).

## Time
All time comes from the transaction datetime in the message (`gl.message.raw['datetime']`), never a host clock,
so validators agree. Windows are policy values (`POLICY.md`), snapshotted into each payment at registration.

## Storage (all in one contract)
`identities`, `screens`, `watchlist` + `wl_ids` (active ids only) + `wl_version`, `invoices` +
`cred_invoices` (per creditor), `payments` (JSON, incl. `log`, `policy`, `consumed`), `committed`, `deposits`,
`disputes`, `escrowed`, `deposits_total`, `policy`, `policy_version`, `admin`, `pending_admin`.

## Invariants (asserted after every step by the fuzz suite)
1. Conservation: value in = value out + `escrowed` + `deposits_total`.
2. `escrowed` = sum of payments that are not SETTLED/REFUNDED; `deposits_total` = sum of open-dispute deposits.
3. `committed[invoice]` = live matched payments + consumed; never above the invoice amount.
4. SETTLED/REFUNDED never change again.
5. Only a payer or beneficiary of a real payment is ever paid, and per address the payouts equal what the
   payment records say is owed.
