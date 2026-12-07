"""Optional value-accounting checks (need real balances AND finalized transfers).

Outgoing payouts are external messages applied on FINALIZATION, so these tests wait for it.
Skipped by default (finality can take long on a real Studio). Enable with:

    CLEARLANE_CHECK_BALANCES=1 gltest tests/integration/test_balances.py -v -s
"""
import os
import pytest
from conftest import *

pytestmark = pytest.mark.skipif(os.environ.get("CLEARLANE_CHECK_BALANCES") != "1",
                                reason="set CLEARLANE_CHECK_BALANCES=1 to run (needs finalized transfers)")


def balance(addr):
    r = rpc("eth_getBalance", [addr, "latest"])["result"]
    return int(r, 16) if isinstance(r, str) else int(r)


def test_contract_balance_equals_escrow_plus_deposits(L):
    pid = L.pay(100)
    assert balance(L.c.address) == 100
    L.to_cleared(pid)
    L.open_dispute(pid)
    t = L.totals()
    assert balance(L.c.address) == t["escrowed"] + t["deposits_total"]


def test_settlement_pays_exactly_the_beneficiary(L):
    pid = L.pay(100); L.to_cleared(pid)
    L.warp(CHALLENGE_WINDOW + 60)
    before_c, before_m = balance(L.carol.address), balance(L.mallory.address)
    receipt = L.c.connect(L.relayer).settle(args=[pid]).transact(
        fees=fee_preset(), transaction_context=L._context(), wait_until="finalized",
        wait_triggered_transactions=True)
    assert tx_execution_succeeded(receipt)
    assert balance(L.carol.address) - before_c == 100
    assert balance(L.mallory.address) == before_m
    assert balance(L.c.address) == 0
