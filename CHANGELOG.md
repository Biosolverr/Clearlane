[CHANGELOG.md](https://github.com/user-attachments/files/35969689/CHANGELOG.md)
# Changelog

Dates are the days the work was done; versions are labels for this repository, not on-chain versions.

## Unreleased / current
* Single contract with the policy engine and address normalisation (see below).

## 0.4 - address normalisation (found live on Studio)
* `register_payment.beneficiary`, `identity_info.addr`, `screen_info.addr`, `propose_admin.new_admin` are `string`
  parameters normalised by `_akey`; garbage reverts `invalid address`.

## 0.3 - external review round
* `rescreen`, party-only `match` retries (3 attempts), exact dispute deposit, `consumed` accounting (fixes the
  DEADLOCK double-pay), transaction datetime from `message.raw`, watchlist cap on active entries, `due_at`
  removed, per-payment `log`, two-step admin rotation, versioned bounded policy snapshotted per payment.

## 0.2 - single contract on GenVM v0.4
* Six contracts merged into one; designated beneficiary; immutable identities with a per-version screening
  cache; per-creditor invoice index; proportional deposit; 50/50 deadlock split; pinned `py-genlayer` runner and
  the `# v0.4.0` header layout.

## 0.1 - first draft (six contracts), never deployed
* See `docs/REVIEW_LOG.md` for what was wrong with it.
