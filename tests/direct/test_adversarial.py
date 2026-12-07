"""Attack scenarios found while auditing the first (6-contract) draft. Each test is an exploit
attempt; it must FAIL to hurt anyone."""
import json
import pytest
from conftest import *


def test_invoice_reference_squatting_cannot_redirect_money(L):
    """Attacker registers an invoice with the SAME ref before the victim pays. The payer designates
    carol as beneficiary, so only carol's invoices are candidates: the attacker can never be credited."""
    L.identity("mallory", "Mallory Trading", "US")
    L.invoice("mallory", amount=1000, ref="INV-2026-001")           # inv-2: same ref, different creditor
    L.llm(match="inv-2")                                            # even a fooled LLM cannot pick it
    pid = L.pay(100); L.to_matched(pid)
    assert L.st(pid) == UNMATCHED
    assert L.c.committed_of("inv-2") == 0
    L.llm(match="inv-1")
    pid2 = L.pay(100, remittance="again"); L.to_cleared(pid2)
    L.warp(L.P['challenge_window'] + 1); L.as_("relayer"); L.c.settle(pid2)
    assert L.paid_to("mallory") == 0 and L.paid_to("carol") == 100


def test_invoice_spam_by_others_cannot_push_out_a_legit_invoice(L):
    L.identity("mallory", "Mallory Trading", "US")
    L.as_("mallory")
    for i in range(210):                                            # more than MAX_SCAN
        L.c.create_invoice(f"spam-{i}", 5)
    pid = L.pay(100); L.to_matched(pid)
    assert L.st(pid) == MATCHED and L.info(pid)["invoice_id"] == "inv-1"


def test_no_role_can_route_money_to_a_third_party(L):
    """Admin, relayers and a bystander call every permissionless entry point: nothing leaks."""
    pid = L.pay(100); L.to_cleared(pid)
    for who in ("admin", "mallory", "relayer"):
        L.as_(who)
        for call in (lambda: L.c.settle(pid), lambda: L.c.decide(pid), lambda: L.c.force_deadlock(pid),
                     lambda: L.c.claim_refund(pid), lambda: L.c.submit_evidence(pid, "x"),
                     lambda: L.c.cancel_invoice("inv-1")):
            with pytest.raises(Exception):
                call()
    L.warp(L.P['challenge_window'] + 1)
    L.as_("mallory"); L.c.settle(pid)                               # anyone may trigger, only carol is paid
    assert {t for t, _ in L.sent} == {str(L.A("carol"))}


def test_payer_cannot_name_himself_as_beneficiary(L):
    L.as_("alice", 10)
    with L.vm.expect_revert("must differ"):
        L.c.register_payment(L.A("alice"), "self")


def test_payment_cannot_be_settled_before_beneficiary_screening(L):
    pid = L.pay(100); L.to_matched(pid)
    L.warp(L.P['challenge_window'] + 1); L.as_("mallory")
    with L.vm.expect_revert("bad state"):
        L.c.settle(pid)


def test_invoice_cannot_be_cancelled_to_dodge_a_committed_payment(L):
    pid = L.pay(100); L.to_cleared(pid)
    L.as_("carol")
    with L.vm.expect_revert("committed"):
        L.c.cancel_invoice("inv-1")


def test_refund_race_with_screening_cannot_double_spend(L):
    """Payer refunds a MATCHED payment after the judge timeout; a late 'screen_beneficiary' must not clear it."""
    pid = L.pay(100); L.to_matched(pid)
    L.warp(L.P['judge_timeout'] + 1)
    L.as_("alice"); L.c.claim_refund(pid)
    L.as_("relayer")
    with L.vm.expect_revert("not MATCHED"):
        L.c.screen_beneficiary(pid)
    L.warp(10 * DAY)
    with L.vm.expect_revert("bad state"):
        L.c.settle(pid)
    assert L.total_sent() == 100
    L.conserved()


def test_frivolous_dispute_costs_a_real_deposit(L):
    """A flat 10-unit toll would let a payer freeze a 1,000,000 payment almost for free."""
    L.invoice(amount=1_000_000, ref="BIG")
    L.llm(match="inv-2")
    pid = L.pay(1_000_000, remittance="BIG"); L.to_cleared(pid)
    assert L.deposit_for(pid) == 50_000
    L.as_("alice", 10)
    with L.vm.expect_revert("deposit must equal"):
        L.c.open_dispute(pid, "e")


def test_deadlock_no_longer_hands_the_payer_a_free_full_refund(L):
    """Engineering ambiguity (NONE x3) used to refund 100% for the price of a small deposit."""
    L.llm(dispute="NONE")
    pid = L.pay(100); L.to_cleared(pid); L.dispute(pid)
    L.warp(L.P['response_window'] + 1); L.as_("relayer")
    for _ in range(3):
        L.c.decide(pid)
    assert L.paid_to("alice") < 100


def test_dispute_after_dispute_deposit_cannot_be_reused(L):
    pid = L.pay(100); L.to_cleared(pid); dep = L.dispute(pid)
    L.warp(L.P['response_window'] + 1); L.as_("relayer"); L.c.decide(pid)
    assert L.c.deposit_info(pid) == 0 and L.totals()["deposits_total"] == 0
    L.as_("alice", dep)
    with L.vm.expect_revert("bad state"):
        L.c.open_dispute(pid, "again")


def test_conservation_across_a_busy_mixed_scenario(L):
    ps = [L.pay(100, remittance=f"r{i}") for i in range(5)]
    for p in ps:
        L.to_cleared(p)
    L.dispute(ps[0]); L.dispute(ps[1])
    L.warp(L.P['response_window'] + 1)
    L.as_("relayer"); L.c.decide(ps[0])                             # PAYER
    L.llm(dispute="CREDITOR"); L.c.decide(ps[1])
    L.warp(L.P['challenge_window'] + 10)
    for p in ps[2:]:
        L.c.settle(p)
    assert L.totals() == {"escrowed": 0, "deposits_total": 0, "payments": 5, "invoices": 1}
    L.conserved()
