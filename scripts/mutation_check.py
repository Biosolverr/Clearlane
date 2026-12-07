#!/usr/bin/env python3
"""Mutation check: break contracts/clearlane.py on purpose, require the direct suite to FAIL for every mutant.

Works on a temporary copy of the repository; the real contract is never touched.
    python scripts/mutation_check.py            # all mutants (slow: ~10 minutes)
    python scripts/mutation_check.py --smoke    # two mutants, ~1 minute
    python scripts/mutation_check.py --only 5   # a single mutant by number
Exit code 1 if any mutant survives. A mutant is first tried against the scenario tests and, only if those pass,
against the fuzz suite.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALL = "json.loads(self.policy)"
MUTANTS = [
    ("decision: DEADLOCK releases the whole invoice amount",
     "            self._uncommit(p['invoice_id'], payer_share)      # only the REFUNDED part reopens the invoice",
     "            self._uncommit(p['invoice_id'], amount)"),
    ("time: host clock instead of the transaction datetime",
     "    ts = _dt.datetime.fromisoformat(str(gl.message.raw['datetime']).replace('Z', '+00:00'))",
     "    ts = _dt.datetime.now(_dt.timezone.utc)"),
    ("rescreen without the list-changed check",
     "        _req(p['held_ver'] != int(self.wl_version), 'watchlist unchanged since the hold')\n", ""),
    ("rescreen resumes a payment that is still flagged",
     "        if v == 'CLEAR':\n            p['hold_reason'] = ''", "        if True:\n            p['hold_reason'] = ''"),
    ("match: a bystander may retry an UNMATCHED payment",
     "            _req(who == p['payer'] or who == p['beneficiary'], 'only a party may retry the match')\n",
     "            pass\n"),
    ("match: unlimited attempts",
     "        _req(p['match_attempts'] < MAX_MATCH_ATTEMPTS, 'no match attempts left')\n", ""),
    ("dispute: deposit may exceed the required amount",
     "_req(dep == self._deposit_required(p), 'deposit must equal the required amount')",
     "_req(dep >= self._deposit_required(p), 'deposit must equal the required amount')"),
    ("watchlist: deactivated ids keep their slot",
     "                self.wl_ids[i] = self.wl_ids[n - 1]\n                self.wl_ids.pop()\n                break",
     "                break"),
    ("accounting: settle forgets `consumed`",
     "        p['consumed'] = p['amount']\n        self._to(p, SETTLED, 'settle')", "        self._to(p, SETTLED, 'settle')"),
    ("auth: claim_refund open to anyone",
     "        _req(str(gl.message.sender_address) == p['payer'], 'only payer')\n        st = p['state']",
     "        st = p['state']"),
    ("auth: update_policy open to anyone",
     "        \"\"\"Applies to payments registered AFTER the update only (each payment snapshots its policy).\"\"\"\n        self._only_admin()",
     "        \"\"\"x\"\"\""),
    ("policy: bounds disabled",
     "        _req(key in pol and lo <= int(pol[key]) <= hi, f'policy.{key} out of bounds [{lo}, {hi}]')", "        pass"),
    ("auth: accept_admin by anyone",
     "        _req(self.pending_admin != '' and str(gl.message.sender_address) == self.pending_admin,\n             'not the pending admin')",
     "        pass"),
    ("window: settle allowed AT the boundary second",
     "_now() > p['cleared_at'] + p['policy']['challenge_window']", "_now() >= p['cleared_at'] + p['policy']['challenge_window']"),
    ("money: deadlock pays the creditor everything",
     "            _send(p['payer'], payer_share)\n            _send(p['beneficiary'], amount - payer_share + dep)",
     "            _send(p['beneficiary'], amount + dep)"),
    ("matching: candidates not scoped to the beneficiary",
     "        ids = self.cred_invoices.get(beneficiary)\n        if ids is None:\n            return out",
     "        ids = self.cred_invoices.get(beneficiary)\n        if ids is None:\n            return out\n        ids = [f'inv-{i}' for i in range(1, int(self.inv_nonce) + 1)]"),
    ("snapshot: live policy in settle",
     "_now() > p['cleared_at'] + p['policy']['challenge_window']", "_now() > p['cleared_at'] + " + ALL + "['challenge_window']"),
    ("snapshot: live policy in open_dispute",
     "_req(_now() <= p['cleared_at'] + p['policy']['challenge_window'], 'challenge window closed')",
     "_req(_now() <= p['cleared_at'] + " + ALL + "['challenge_window'], 'challenge window closed')"),
    ("snapshot: live policy in decide",
     "d['opened_at'] + p['policy']['response_window']", "d['opened_at'] + " + ALL + "['response_window']"),
    ("snapshot: live policy in force_deadlock",
     "p['disputed_at'] + p['policy']['dispute_deadline']", "p['disputed_at'] + " + ALL + "['dispute_deadline']"),
    ("snapshot: live policy in claim_refund",
     "p['updated_at'] + p['policy']['judge_timeout']", "p['updated_at'] + " + ALL + "['judge_timeout']"),
    ("snapshot: live policy for the deposit",
     "        pol = p['policy']\n        return max", "        pol = " + ALL + "\n        return max"),
    ("snapshot: live policy for the deadlock split",
     "amount * int(p['policy']['deadlock_payer_bps']) // 10000", "amount * int(" + ALL + "['deadlock_payer_bps']) // 10000"),
    ("money: settle pays one unit too much",
     "        _send(p['beneficiary'], p['amount'])\n\n    # ---------------------------------------------------------------- refund",
     "        _send(p['beneficiary'], p['amount'] + 1)\n\n    # ---------------------------------------------------------------- refund"),
    ("address: no normalisation",
     "    if isinstance(x, Address):\n        return str(x)\n    if isinstance(x, (bytes, bytearray)):",
     "    return str(x)\n    if isinstance(x, (bytes, bytearray)):"),
    ("address: no hex validation",
     "        _req(len(h) == 40 and all(c in '0123456789abcdef' for c in h), 'invalid address')\n",
     "        h = (h + '0' * 40)[:40]\n"),
    ("address: beneficiary not normalised",
     "        ben = _akey(beneficiary)", "        ben = str(beneficiary)"),
]


def run(cmd, cwd):
    env = dict(os.environ)
    env.setdefault("GENVM_VERSION", "v0.6.0-rc17")
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
    return [ln for ln in r.stdout.splitlines() if ln.startswith(("FAILED", "ERROR"))]


def main():
    args = sys.argv[1:]
    selected = list(enumerate(MUTANTS, 1))
    if "--smoke" in args:
        selected = [selected[0], selected[13]]
    if "--only" in args:
        n = int(args[args.index("--only") + 1])
        selected = [selected[n - 1]]
    orig = (ROOT / "contracts" / "clearlane.py").read_text()
    tmp = Path(tempfile.mkdtemp(prefix="clearlane-mut-"))
    shutil.copytree(ROOT, tmp / "repo", ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "artifacts"))
    work = tmp / "repo"
    survivors = 0
    try:
        for num, (name, old, new) in selected:
            if old not in orig:
                print(f"{num:2d}. ANCHOR NOT FOUND (contract changed, update the mutant): {name}")
                survivors += 1
                continue
            (work / "contracts" / "clearlane.py").write_text(orig.replace(old, new, 1))
            # docs-in-sync compares checksums and generated docs, so it fails for ANY mutant: leave it out
            base = ["python", "-m", "pytest", "tests/direct", "-q", "-x", "-p", "no:cacheprovider",
                    "--deselect", "tests/direct/test_docs_in_sync.py"]
            fails = run(base + ["--deselect", "tests/direct/test_fuzz.py"], work)
            how = "tests"
            if not fails:
                fails = run(["python", "-m", "pytest", "tests/direct/test_fuzz.py", "-q", "-x", "-p", "no:cacheprovider"], work)
                how = "fuzz"
            if fails:
                print(f"{num:2d}. caught by {how:5s} {name}")
            else:
                print(f"{num:2d}. SURVIVED          {name}")
                survivors += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(selected) - survivors}/{len(selected)} mutants caught")
    sys.exit(1 if survivors else 0)


if __name__ == "__main__":
    main()
