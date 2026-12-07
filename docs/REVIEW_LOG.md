# Review log

How the design got here. Every item has a test; the threat model lists the resulting guarantees.

## Round 0: first draft (six contracts), never deployed
Vault, registry, matcher, screen, gate, arbiter. Problems found on review: an invented SDK API (`gl.env.*`),
cross-contract writes assumed synchronous and atomic (on GenLayer they are asynchronous messages), consensus
through `prompt_non_comparative` for settlement decisions, `try/except` around consensus used as a fail-safe
(an undetermined transaction leaves no trace), a dispute-round counter that could never reach its limit,
undefined constants, a `currency` label that protected nothing.

## Round 1: single contract
Decision: **one contract**. The gate only forwarded a call; the registry's data had to be re-read by the vault
every step; each verdict arrived as a later async message. In one contract the verdict and the state change are
one transaction. Found and fixed in the rewrite: invoice-reference squatting (payer now designates the
beneficiary), identity renaming (immutable identity, cached verdicts), candidate-window DoS (per-creditor index),
free dispute griefing (proportional deposit), engineered deadlock (50/50 split), dedup key blocking recurring
payments, settle/dispute boundary, UNMATCHED waiting 7 days, empty watchlist meaning "clear", self-payment.

## Round 2: GenVM v0.4 / Studio v0.123
The header must be `# v0.4.0` + pinned runner + empty line (comments glued under the header make the schema
unloadable); `gl.vm.run_nondet` must be called literally for the AST lint; fees on every write.

## Round 3: external review (S1-S5, D1-D5, policy idea) and what was done
| Item | Verdict | Outcome |
|---|---|---|
| S1 host clock | confirmed | `message.raw['datetime']` |
| D1 DEADLOCK double-pay | confirmed, a real bug | `consumed` accounting; only the refunded part reopens an invoice |
| S2 refund from MATCHED | premise partly wrong, **not applied as written** | CLEARED is never refundable and the window starts at CLEARED, so `cleared_at + window` is meaningless for MATCHED; a MATCHED refund is stall recovery that the creditor can freeze by calling `screen_beneficiary` |
| D2 strict consensus | real, not fixable in code | documented; measurement test provided; judgments are retryable |
| S3 HELD dead end | confirmed | `rescreen` after a watchlist change |
| S4 watchlist cap | confirmed | cap counts active entries; swap-remove |
| D5 UNMATCHED terminal | applied with limits | party-only retry, 3 attempts (a bystander re-rolling someone's refund would be griefing) |
| Policy agent idea | core implemented | versioned, bounded, per-payment snapshot; tracking an external policy source is post-MVP |
| S5 README overstated | confirmed | corrected: only same-address renaming is closed |
| D3 deposit overpay | confirmed | exact deposit |
| D4 silent default judgment / events | documented | an on-chain `log` per payment instead of events (events are not executed by direct mode and add schema risk) |
| `due_at`, admin rotation, `_clean` first line, `screens` growth, `emit_transfer` failure | removed / added / documented | see code and `THREAT_MODEL.md` |

## Round 4: found while testing on Studio
Address arguments only matched in one exact spelling, so a UI that sent another spelling got
"unknown identity" and a generic "Error getting the contract state". Address parameters are now strings
normalised by `_akey` (any case, with or without `0x`, or bytes). Contract changes were redeployed and the
whole scenario set was re-run on the new address.
