"""D2 measurement: how often does REAL consensus reject a judgment transaction?

Consensus here is strict equality of one whitelisted token across all validators, so a single dissenting
validator leaves the transaction without effect. Mocks cannot measure that rate; only a live Studio with its
real LLM validators can. Skipped by default. Run, for example:

    CLEARLANE_MEASURE=20 gltest tests/integration/test_consensus_rate.py -v -s

It runs N fresh payments through screen_originator / match / screen_beneficiary WITHOUT mocks and prints the
share of judgment transactions that were rejected, errored or left the payment unchanged. Use the number to
set expectations (judgment calls are permissionless and idempotent: retrying is the intended remedy).
"""
import os
import pytest
from conftest import *

N = int(os.environ.get("CLEARLANE_MEASURE", "0"))
pytestmark = pytest.mark.skipif(N <= 0, reason="set CLEARLANE_MEASURE=<N payments> to measure live consensus")


def real_tx(L, who, method, args):
    """Submit WITHOUT mock validators: the node's real validators judge."""
    ctx = {"genvm_datetime": iso(L.now)}
    try:
        receipt = getattr(L.c.connect(who), method)(args=args).transact(
            fees=fee_preset(), wait_until=WAIT_UNTIL, transaction_context=ctx)
        return "ok" if tx_execution_succeeded(receipt) and status_ok(receipt) else "no-effect"
    except Exception as exc:                                  # timeout / undetermined / node error
        return "error:" + type(exc).__name__


def test_measure_live_consensus_rejection_rate(L):
    outcomes = {"ok": 0, "no-effect": 0}
    for i in range(N):
        pid = L.pay(100, remittance=f"Invoice INV-2026-001 live-{i}")
        for method in ("screen_originator", "match", "screen_beneficiary"):
            r = real_tx(L, L.relayer, method, [pid])
            outcomes[r] = outcomes.get(r, 0) + 1
            if r != "ok":
                break
    total = sum(outcomes.values())
    print(f"\n[consensus-rate] judgment tx: {total}, breakdown: {outcomes}, "
          f"rejected/failed share: {100 * (total - outcomes['ok']) / max(total, 1):.1f}%")
    assert total > 0
