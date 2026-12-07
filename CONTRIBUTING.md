[CONTRIBUTING.md](https://github.com/user-attachments/files/35970325/CONTRIBUTING.md)
# Contributing

ClearLane is a prototype; changes are welcome but the bar is "prove it".

1. `make install`, then `make check` (lint + generated-docs check + the direct suite). All of it must pass.
2. **Every behaviour change needs a test that fails without it.** Prefer a scenario test in `tests/direct`; for
   anything that moves money or accounting also keep the fuzz invariants in `tests/direct/test_fuzz.py` true.
3. `docs/API.md` and `docs/POLICY.md` are generated: run `make docs` after touching `contracts/clearlane.py`.
   `docs/DEPLOYMENT.md` carries the SHA-256 of the contract; a test fails until you update it.
4. **After a contract change that has been deployed, redeploy and re-run ALL scenarios** (direct tests, the gltest
   suite, the manual runbook) on the new address. Results from an earlier deployment are not evidence for the new one.
5. Do not add a feature that lets any role route funds to someone other than the payer or the designated
   beneficiary. That property is the point of the design (see `docs/THREAT_MODEL.md`).
6. Security issues: see `SECURITY.md`, do not open a public issue.
