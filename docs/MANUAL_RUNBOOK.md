# Manual runbook (Studio UI)

Every method of the contract is exercised below. Run it on **one** deployment, top to bottom. Payment ids
(`pay-N`) are assigned in order, so repeating a step shifts the numbers: keep the table honest by noting what
you actually got. After any contract change: redeploy and re-run **everything** on the new address.

## Prerequisites
* Five funded accounts: ADMIN (the deployer), ALICE (payer), BOB (payer whose name is on the watchlist),
  CAROL (creditor), MALLORY (bystander). Copy their addresses; address arguments accept any hex spelling.
* Roughly 15 GEN on ALICE (payments and deposits of 1 GEN each, most come back) and 2 GEN on BOB, plus fees.
* Short windows set in step S1. Policy is snapshotted per payment, so do S1 **before** the first payment.
* Units: payable **Value** = whole GEN here (check with the first payment); `amount` of `create_invoice` = wei.
  `PAY` = Value `1`; `DEP` = Value `1`; invoice 10 GEN = `10000000000000000000`; 1.5 GEN = `1500000000000000000`.
* Reads cost nothing. For every transaction look at status **and** result: an expected revert is status
  ACCEPTED with Result ERROR and `[rollback] <text>`.
* Timers (policy S1): `judge_timeout` 300 s, `challenge_window` 600 s, `response_window` 120 s,
  `dispute_deadline` 900 s. Record `cleared_at` / `disputed_at` from `payment_info` when a step says so.

State ids: 0 RECEIVED, 1 SCREENED, 2 UNMATCHED, 3 MATCHED, 4 HELD, 5 CLEARED, 6 DISPUTED, 7 SETTLED, 8 REFUNDED.

## S. Setup
| # | Account | Method | Fields | Expect |
|---|---|---|---|---|
| S1 | ADMIN | `update_policy` | `300, 600, 120, 900, 1000000000000000000, 100, 5000` | OK; `policy_info` version 2 |
| S2 | ADMIN | `add_watchlist_entry` | `wl-1`, `Ivan Petrov`, `RU`, `test` | OK; `watchlist_version` 1 |
| S3 | ADMIN | `add_watchlist_entry` | same fields | ERROR `entry exists` |
| S4 | ALICE | `register_identity` | `Alice Ltd`, `GB` | OK |
| S5 | BOB | `register_identity` | `Ivan Petrov`, `RU` | OK |
| S6 | CAROL | `register_identity` | `Carol Corp`, `DE` | OK |
| S7 | MALLORY | `register_identity` | `Mallory Trading`, `US` | OK |
| S8 | ALICE | `register_identity` | `Other Name`, `US` | ERROR `identity already set` |
| S9 | CAROL | `create_invoice` | `INV-2026-001`, `10000000000000000000` | `inv-1` |
| S10 | MALLORY | `create_invoice` | `INV-2026-001`, `10000000000000000000` | `inv-2` (same ref: used in D) |
| S11 | MALLORY | `create_invoice` | `X`, `0` | ERROR `amount must be positive` |
| S12 | any | reads | `identity_info(<ALICE>)`, `invoice_info(inv-1)`, `totals` | name/country; creditor CAROL, amount 10 GEN; `invoices` 2 |

## A. Intake negatives
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| A1 | ALICE | `register_payment` | `<CAROL>`, `x` | 0 | ERROR `no value attached` |
| A2 | ALICE | `register_payment` | `<ALICE>`, `x` | 1 | ERROR `payer and beneficiary must differ` |

## B. Judge timeout (`pay-1`, stays RECEIVED)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| B1 | ALICE | `register_payment` | `<CAROL>`, `stall test received` | 1 | `pay-1`; `payment_info`: state 0, `amount` = 1 GEN in wei, `policy_version` 2 |
| B2 | ALICE | `claim_refund` | `pay-1` (within 5 min) | 0 | ERROR `judge timeout not reached` |
| B3 | ALICE | `claim_refund` | `pay-1` (after 300 s) | 0 | state 8; 1 GEN returned after finalization |

## C. Stalled MATCHED payment (`pay-2`)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| C1 | ALICE | `register_payment` | `<CAROL>`, `Payment for invoice INV-2026-001` | 1 | `pay-2` |
| C2 | MALLORY | `screen_originator`, then `match` | `pay-2` | 0 | state 1 (`screen_info(<ALICE>)` = CLEAR v1), then state 3, `invoice_id` `inv-1` |
| C3 | any | `committed_of` | `inv-1` | - | 1 GEN in wei |
| C4 | MALLORY | `claim_refund` | `pay-2` | 0 | ERROR `only payer` |
| C5 | ALICE | `claim_refund` | `pay-2` (>300 s after MATCHED) | 0 | state 8; `committed_of(inv-1)` back down |

## D. Settlement and the squatting attempt (`pay-3`)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| D1 | ALICE | `register_payment` | `<CAROL>`, `Payment for invoice INV-2026-001` | 1 | `pay-3` |
| D2 | MALLORY | `screen_originator`, `match`, `screen_beneficiary` | `pay-3` | 0 | states 1, 3 (`inv-1`), 5. Note `cleared_at` |
| D3 | any | `committed_of` | `inv-2` | - | `0` (the squatter is never credited) |
| D4 | ALICE | `claim_refund` | `pay-3` | 0 | ERROR `not refundable: use dispute` |
| D5 | MALLORY | `settle` | `pay-3` (before `cleared_at`+600) | 0 | ERROR `challenge window open` |
| D6 | MALLORY | `settle` | `pay-3` (after `cleared_at`+600) | 0 | state 7; CAROL gets 1 GEN after finalization |
| D7 | MALLORY | `settle` | `pay-3` | 0 | ERROR `bad state` |

## E. Dispute decided for the payer (`pay-4`)
Reach CLEARED as in D1-D2, then within 600 s of `cleared_at`:
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| E1 | any | `required_deposit` | `pay-4` | - | 1 GEN in wei |
| E2 | MALLORY | `open_dispute` | `pay-4`, `x` | 1 | ERROR `only payer` |
| E3 | ALICE | `open_dispute` | `pay-4`, `x` | 2 | ERROR `deposit must equal the required amount` |
| E4 | ALICE | `open_dispute` | `pay-4`, `Goods never delivered, no tracking, supplier unresponsive` | 1 | state 6. Note `disputed_at` |
| E5 | MALLORY | `settle` | `pay-4` | 0 | ERROR `bad state` |
| E6 | MALLORY | `decide` | `pay-4` (at once) | 0 | ERROR `creditor response window open` |
| E7 | MALLORY | `submit_evidence` | `pay-4`, `hi` | 0 | ERROR `not a party` |
| E8 | ALICE | `submit_evidence` | `pay-4`, `Courier confirmed non-delivery by email` | 0 | OK |
| E9 | MALLORY | `decide` | `pay-4` (>=120 s after E4) | 0 | real verdict: PAYER -> state 8, ALICE gets payment + deposit; CREDITOR -> state 7; NONE -> still 6, repeat (3 unclear rounds end in the 50/50 deadlock) |
| E10 | any | `deposit_info`, `dispute_info` | `pay-4` | - | `0`; evidence of both parties |

## F. Dispute decided for the creditor (`pay-5`)
Reach CLEARED, open the dispute within 600 s (`I changed my mind about the order`), then:
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| F1 | CAROL | `submit_evidence` | `pay-5`, `Delivered on 3 Jan, signed delivery note, order fulfilled in full` | 0 | OK |
| F2 | MALLORY | `decide` | `pay-5` (no waiting: both parties heard) | 0 | CREDITOR -> state 7, `consumed` = 1 GEN, CAROL gets payment + deposit. If PAYER, repeat on a new payment with stronger creditor evidence |

## G. Sanctions (`pay-6`, payer BOB)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| G1 | BOB | `register_payment` | `<CAROL>`, `Invoice INV-2026-001` | 1 | `pay-6` |
| G2 | MALLORY | `screen_originator` | `pay-6` | 0 | state 4, `hold_reason` `flag:wl-1`; `screen_info(<BOB>)` = `FLAG:wl-1` |
| G3 | MALLORY | `claim_refund` | `pay-6` | 0 | ERROR `only payer` |
| G4 | BOB | `claim_refund` | `pay-6` | 0 | state 8 at once |
| G5 | BOB | `claim_refund` | `pay-6` | 0 | ERROR `not refundable: use dispute` |

## H. Unmatched and match retries (`pay-7`)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| H1 | ALICE | `register_payment` | `<CAROL>`, `thanks for lunch` | 1 | `pay-7` |
| H2 | MALLORY | `screen_originator`, `match` | `pay-7` | 0 | state 1, then 2 (UNMATCHED), `match_attempts` 1 |
| H3 | MALLORY | `match` | `pay-7` | 0 | ERROR `only a party may retry the match` |
| H4 | ALICE, then CAROL | `match` | `pay-7` | 0 | attempts 2 and 3 (normally still 2) |
| H5 | ALICE | `match` | `pay-7` | 0 | ERROR `no match attempts left` |
| H6 | ALICE | `claim_refund` | `pay-7` | 0 | state 8 at once |

## I. Invoice overflow and cancel (`pay-8`, `pay-9`, `inv-3`)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| I1 | CAROL | `create_invoice` | `INV-2026-002`, `1500000000000000000` | 0 | `inv-3` |
| I2 | ALICE | `register_payment` x2 | `<CAROL>`, `Invoice INV-2026-002 part 1` / `part 2` | 1 | `pay-8`, `pay-9` |
| I3 | MALLORY | `screen_originator`, `match` on each | | 0 | `pay-8` state 3 (`inv-3`); `pay-9` state 2 (remaining 0.5 GEN < 1 GEN) |
| I4 | any | `committed_of` | `inv-3` | - | 1 GEN, never above 1.5 GEN |
| I5 | CAROL | `cancel_invoice` | `inv-3` | 0 | ERROR `invoice has committed payments` |
| I6 | MALLORY | `cancel_invoice` | `inv-3` | 0 | ERROR `only creditor` |
| I7 | ALICE | `claim_refund` | `pay-9`; then `pay-8` after 300 s | 0 | state 8 each; `committed_of(inv-3)` 0 |
| I8 | CAROL | `cancel_invoice` | `inv-3` | 0 | OK, `invoice_info` state 1 |

## J. Deadlock by time (`pay-10`)
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| J1 | ALICE / MALLORY | pay, `screen_originator`, `match`, `screen_beneficiary` | `pay-10` | 1 / 0 | state 5. Note `cleared_at` |
| J2 | ALICE | `open_dispute` | `pay-10`, `Item not received, tracking shows no delivery` | 1 | state 6 (within 600 s). Note `disputed_at`; do not call `decide` |
| J3 | MALLORY | `force_deadlock` | `pay-10` (at once) | 0 | ERROR `dispute deadline not reached` |
| J4 | MALLORY | `force_deadlock` | `pay-10` (>=900 s after J2) | 0 | state 8, `consumed` 0.5 GEN; ALICE gets 0.5 GEN, CAROL gets 0.5 GEN + the deposit |
| J5 | MALLORY | `force_deadlock` | `pay-10` | 0 | ERROR `bad state` |
| J6 | any | `committed_of` | `inv-1` | - | accounting kept the creditor's 0.5 GEN: a fresh payment cannot be double-credited |

## K. Rescreen (`pay-11`, payer BOB). Do this after J2 (it changes the watchlist version).
| # | Account | Method | Fields | Value | Expect |
|---|---|---|---|---|---|
| K1 | BOB | `register_payment` | `<CAROL>`, `Invoice INV-2026-001` | 1 | `pay-11` |
| K2 | MALLORY | `screen_originator` | `pay-11` | 0 | state 4 at once (cached FLAG) |
| K3 | MALLORY | `rescreen` | `pay-11` | 0 | ERROR `watchlist unchanged since the hold` |
| K4 | ADMIN | `add_watchlist_entry` | `wl-2`, `Evil Corp`, `KP`, `test` | 0 | version 2 |
| K5 | MALLORY | `rescreen` | `pay-11` | 0 | OK, BOB still flagged: state 4, log `rescreen:flag:wl-1` |
| K6 | MALLORY | `rescreen` | `pay-11` | 0 | ERROR `watchlist unchanged since the hold` |
| K7 | MALLORY | `deactivate_watchlist_entry` | `wl-1` | 0 | ERROR `only admin` |
| K8 | ADMIN | `deactivate_watchlist_entry` | `wl-1` | 0 | version 3 |
| K9 | ADMIN | `deactivate_watchlist_entry` | `wl-1` | 0 | ERROR `already inactive` |
| K10 | MALLORY | `rescreen` | `pay-11` | 0 | state 1 (CLEAR under the new list), `hold_reason` empty |
| K11 | BOB | `claim_refund` | `pay-11` (after 300 s) | 0 | state 8 |

## L. Policy and admin (last: the admin changes)
| # | Account | Method | Fields | Expect |
|---|---|---|---|---|
| L1 | MALLORY | `update_policy` | `300, 600, 120, 900, 1000000000000000000, 100, 5000` | ERROR `only admin` |
| L2 | ADMIN | `propose_admin` | `<BOB>` | OK |
| L3 | MALLORY | `accept_admin` | - | ERROR `not the pending admin` |
| L4 | BOB | `accept_admin` | - | OK |
| L5 | ADMIN (old) | `add_watchlist_entry` | `wl-9`, `Test Person`, `FR`, `test` | ERROR `only admin` |
| L6 | BOB | `add_watchlist_entry` | same | OK, `watchlist_version` 4 |
| L7 | BOB | `accept_admin` | - | ERROR `not the pending admin` |
| L8 | BOB | `update_policy` | `99, 600, 120, 900, 1000000000000000000, 99, 5000` | ERROR `policy.deposit_bps out of bounds [100, 5000]` |
| L9 | any | `payment_info` | `pay-3` | `policy_version` 2 and the old snapshot, whatever the current policy is |

## Final checks
* `totals`: `escrowed` equals the sum of payments that are not in state 7/8; `deposits_total` 0 once all disputes are closed.
* The contract balance in the explorer equals `escrowed + deposits_total` (payouts arrive after finalization).
* No payout ever went to MALLORY.
* `committed_of(inv-1)` = settled (`pay-3`) + creditor-won (`pay-5`) + the creditor's deadlock half (`pay-10`),
  plus the creditor-won `pay-4` if its verdict was CREDITOR.
