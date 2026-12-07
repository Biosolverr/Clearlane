[SECURITY.md](https://github.com/user-attachments/files/35973273/SECURITY.md)
# Security policy

**Status: prototype, not audited.** ClearLane is a hackathon-grade reference implementation. Do not put real
funds into it. The honest list of what is and is not protected is in `docs/THREAT_MODEL.md`.

## Reporting a vulnerability
Please do **not** open a public issue for a security problem. Use GitHub's private vulnerability reporting
("Security" tab, "Report a vulnerability") on this repository. If that is unavailable, open an issue that
contains no details and only asks the maintainer for a private channel.
(No contact address is published in this repository: the maintainer should add one here before a public release.)

A useful report contains: the method and arguments, the contract state before, the observed result, and a
failing test in `tests/direct` if you can write one (see `tests/direct/conftest.py` for the harness).

## What counts as a vulnerability here
* Any sequence that pays an address that is neither the payer nor the beneficiary the payer designated.
* Any sequence that breaks an invariant in `docs/ARCHITECTURE.md` (conservation, accounting, final states).
* A way for a non-admin to change policy or the watchlist, or for the admin to alter a payment in flight.
* A way to make a payment unrecoverable (no refund, settle, dispute or time-based exit).

## Out of scope / already documented
Sybil identities without a KYC oracle, steering an LLM verdict with persuasive text inside the bounds the
contract enforces, and the other items under "Residual risks" in `docs/THREAT_MODEL.md`.

## Supported versions
Only the latest commit. A deployed contract is immutable: a fix means a new deployment, and results from an
earlier deployment are not evidence for the new one (`CONTRIBUTING.md`).
