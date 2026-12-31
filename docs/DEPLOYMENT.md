# Deployment (GenLayer Studio v0.123 / GenVM v0.4)

## File header
The first lines of `contracts/clearlane.py` must be exactly:

```
# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

```
Line 1 `# v0.4.0`, line 2 the pinned runner, line 3 empty. GenVM concatenates every consecutive leading `#` line
into the runner JSON, so **no comment may be glued under the header**. (An earlier archive used
`py-genlayer:latest` and had comments under the header: Studio answered "Could not load contract schema".)
`tests/direct/test_schema.py` guards the layout.

## Contract checksum
SHA-256 of `contracts/clearlane.py`: `e525e9cd7be184867a2fdc023fed1e5c5fa48c06f833badca78bec8c9dea58a0`

Compare it with the source shown in the explorer for your deployed address (a test fails if this line is stale).
The repository cannot prove what is deployed at an address; the checksum only lets you compare.

## Versions
The contract changed after the manual Studio run (intake pause, beneficiary-hold delay, one exit after the deadline,
policy corridor). The manual evidence belongs to the previous version, SHA-256
`b381fcd623e2929887b65430d9f857e0a9c1e888b5a3514c4db747e18874ef8f`; the current version must be deployed and the whole
runbook re-run on its address before it counts as tested (`TEST_EVIDENCE.md`).

## Steps
1. Open Studio, load `contracts/clearlane.py`, deploy with **no constructor arguments**. The deploying account
   becomes the admin. Note the address.
2. Every deploy and write needs fees on v0.123 (`FeesDistributionMissing` otherwise). The Studio UI fills them in;
   the gltest harness estimates them per transaction (`docs/TESTING.md`).
3. Initial setup, in this order (a payment snapshots the policy when it is registered):
   1. `update_policy(...)` if you want non-default windows (admin). Short demo values: `300, 600, 120, 900,
      1000000000000000000, 100, 5000`.
   2. `add_watchlist_entry(...)` (admin). **Without an entry every screening ends HELD (`no_watchlist`).**
   3. `register_identity(name, country)` from every payer and creditor account.
   4. `create_invoice(ref, amount)` from each creditor (`amount` in wei).
4. Run the scenarios (`MANUAL_RUNBOOK.md`) on this address.

## Units (a frequent source of mistakes)
* Contract amounts (`create_invoice.amount`, policy `min_deposit`, everything returned by the views) are **wei**.
* In the Studio UI the **Value** field of a payable call was observed to take **whole GEN** (Value `1` produced
  `amount: 1000000000000000000`), while numeric argument fields take integers only, so an invoice of 10 GEN is
  typed as `10000000000000000000`. Check the unit of your Studio build with the first payment (`payment_info.amount`).
* The numeric fields accept only integers: size the demo so that payments and deposits are whole GEN
  (`min_deposit` = 1 GEN in wei and `deposit_bps` = 100 makes every deposit exactly 1 GEN below 100 GEN).

## Studio behaviours seen while testing
* A revert is shown as a transaction with status ACCEPTED/FINALIZED and **Result: ERROR** plus a
  `[rollback] <message>` line per validator (the message is the revert text from `docs/API.md`).
* The unspent part of the pre-paid fee (about 0.1 GEN for a reverting transaction) is refunded when the
  transaction is FINALIZED, not at ACCEPTED.
* Outgoing payouts appear under the transaction as an *external message* with mode `finalized`; the balance
  changes only after finalization.
* The UI sometimes shows a red "Internal error" or "Error getting the contract state" without sending the
  transaction (observed repeatedly, including right after a Studio update). Check `payment_info` before
  retrying: the transaction may already have gone through, and every retry costs a fee.
* "Simulation Mode" (next to Write Methods) only simulates: leave it off for real transactions.
* A read of an unknown id returns an error rather than an empty value (`payment_info` of a non-existent pid);
  `committed_of` of an unknown invoice returns `0` silently, so mistype-check ids.

## Deployments
Fill in after you deploy (the repository does not know your addresses):

| Network | Address | Admin | Policy version | Date | Notes |
|---|---|---|---|---|---|
| Studio v0.123.x | _fill in_ | _fill in_ | _fill in_ | | |

Rule for reviewers' submissions: after any contract change, redeploy and re-run **all** scenarios on the final
address; reviewers receive the address, so the runs must be visible on exactly that address.
