[TESTING.md](https://github.com/user-attachments/files/37052647/TESTING.md)
# Testing

| Layer | Command | Needs | Status of the author's runs |
|---|---|---|---|
| Lint + SDK validation + schema | `make lint` | `pip install -r requirements-dev.txt`, GitHub access | passed |
| Generated docs up to date | `make docs-check` | - | passed |
| Direct suite | `make test` | GitHub access on first run (SDK, ~300 MB) | passed |
| gltest integration | `make test-integration` | a running Studio/localnet | passed on the local simulator `glsim` with workarounds; **not run on a real Studio** |
| Mutation check | `make mutation` | ~10 min | see `TEST_EVIDENCE.md` |
| Manual runbook | `docs/MANUAL_RUNBOOK.md` | Studio v0.123 + 5 funded accounts | run by hand on Studio, see `TEST_EVIDENCE.md` |

## Direct suite (`tests/direct`)
The real contract code runs in-process on the GenVM v0.4 Python SDK (`GENVM_VERSION=v0.6.0-rc17`, set in
`tests/direct/conftest.py`). Only two things are replaced: LLM calls (`vm.mock_llm`) and the outgoing transfer
(`_send`, recorded). The harness also mirrors the virtual clock into `message.raw['datetime']`, because
gltest's `warp` only patches `datetime.now`.

| File | Covers |
|---|---|
| `test_basics.py` | identities, watchlist, invoices, payment intake |
| `test_pipeline.py` | screening, caching, matching, settlement, refunds, validator semantics, closure pickling |
| `test_dispute.py` | deposits, evidence, verdicts, deadlock split, `force_deadlock` |
| `test_adversarial.py` | attack scenarios (squatting, spam, third-party payouts, boundary and race cases) |
| `test_review_fixes.py` | one group per external review item, the policy engine, admin rotation, audit trail |
| `test_addresses.py` | every accepted address encoding, garbage rejected |
| `test_schema.py` | header layout, schema of every public method, AST lint |
| `test_docs_in_sync.py` | generated docs are current, referenced tests exist, links resolve, checksum matches |
| `test_fuzz.py` | 100 random walks x 140 steps with invariants after every step (see `ARCHITECTURE.md`) |

The fuzz suite has a guard test that fails if the walks stop reaching the deep states (CLEARED, DISPUTED,
SETTLED, HELD, rescreens, split deadlocks). A failing seed is printed in the failure message.

## gltest integration suite (`tests/integration`)
Run against a started Studio (default network `localnet`, `http://localhost:4000/api`) from the repository root:
```
gltest tests/integration -v -s
```
* Deterministic: validators answer from **mock LLM responses** keyed by prompt substrings
  (`sanctions screening engine`, `payment-matching engine`, `dispute arbitrator`). Whether your Studio matches
  mock keys by substring is **unverified**.
* The 3-day windows need no waiting: each transaction carries a virtual `genvm_datetime`.
* Every deploy/write carries an estimated fee. Knobs: `CLEARLANE_LEADER_TU` (default 100),
  `CLEARLANE_VALIDATOR_TU` (default 200), `CLEARLANE_WAIT_FINALIZED=1`; `gltest ... --fee-profile fee-profile.json`
  measures real budgets.
* Status **and** execution result are checked; `why=` asserts the revert *message*, so a revert for the wrong
  reason fails.
* Optional (skipped by default): `CLEARLANE_CHECK_BALANCES=1` (balance and payout checks, needs finalization),
  `CLEARLANE_MEASURE=20` (`test_consensus_rate.py`: share of judgment transactions rejected by real validators).

## Mutation check
`scripts/mutation_check.py` breaks the contract in 35 deliberate ways (off-by-one windows, forgotten
accounting, open authorisation, wrong payee, stale caches, missing normalisation, ...) and requires the
direct suite to fail for each. Three mutants initially survived because the policy-snapshot tests covered only
some fields; the tests were strengthened until all were caught.

## Running the integration suite on the hosted Studio (what was learned)
* The hosted Studio allows **500 requests per hour**; the whole suite needs about 3000. The harness throttles to
  450/h (`CLEARLANE_RPC_PER_HOUR`, `0` disables it) and waits out rate-limit errors, but a full run would take
  hours. Use a local Studio or the simulator for the whole suite and run single tests on the hosted one.
* Never run several `gltest` windows in parallel against the hosted Studio: they share the limit.
* Use `--default-wait-interval 8000` to poll less often. `CLEARLANE_WAIT_FINALIZED=1` waits for finalization on every
  transaction; LLM-judging calls already wait for it by default (`CLEARLANE_FINALIZE_LLM=0` turns that off).
* Two LLM transactions in a row ended Undetermined (`committee_unavailable`) on the hosted Studio before the harness
  waited for finalization; whether the wait fixes it is unconfirmed (`TEST_EVIDENCE.md`, section 3).
