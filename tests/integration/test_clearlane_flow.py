"""End-to-end ClearLane scenarios through the real transaction lifecycle.

Each test deploys a fresh contract, so tests are independent and can run in any order."""
import json
import pytest
from conftest import *


# ============================================================ setup & identity
def test_setup_state(L):
    assert L.read("watchlist_version") == 1
    assert json.loads(L.read("identity_info", [L.alice.address]))["name"] == "Alice Ltd"
    assert json.loads(L.read("invoice_info", ["inv-1"]))["creditor"].lower() == L.carol.address.lower()
    assert L.totals() == {"escrowed": 0, "deposits_total": 0, "payments": 0, "invoices": 1}


def test_identity_is_immutable_and_required(raw):
    raw.tx(raw.alice, "register_identity", ["Alice Ltd", "GB"])
    raw.tx(raw.alice, "register_identity", ["Another Name", "US"], ok=False, why="already set")
    raw.tx(raw.carol, "create_invoice", ["R", 100], ok=False, why="identity")
    raw.tx(raw.alice, "register_payment", [raw.carol.address, "x"], value=10, ok=False, why="identity")


# ============================================================ happy path
def test_happy_path_to_settlement(L):
    pid = L.pay(100)
    assert L.state(pid) == RECEIVED and L.totals()["escrowed"] == 100
    L.to_screened(pid);  assert L.state(pid) == SCREENED
    L.tx(L.relayer, "match", [pid]);  assert L.state(pid) == MATCHED
    assert L.info(pid)["invoice_id"] == "inv-1" and L.committed("inv-1") == 100
    L.tx(L.relayer, "screen_beneficiary", [pid]);  assert L.state(pid) == CLEARED

    L.warp(CHALLENGE_WINDOW - 60)
    L.tx(L.relayer, "settle", [pid], ok=False, why="challenge window open")
    L.warp(120)
    L.tx(L.relayer, "settle", [pid])
    assert L.state(pid) == SETTLED and L.totals()["escrowed"] == 0
    L.tx(L.relayer, "settle", [pid], ok=False, why="bad state")


def test_challenge_window_counts_from_clearing(L):
    pid = L.pay(100); L.to_matched(pid)
    L.warp(4 * DAY)                                       # beneficiary screening happens late
    L.tx(L.relayer, "screen_beneficiary", [pid])
    L.warp(3600)
    L.tx(L.relayer, "settle", [pid], ok=False, why="challenge window open")
    L.warp(CHALLENGE_WINDOW)
    L.tx(L.relayer, "settle", [pid])
    assert L.state(pid) == SETTLED


# ============================================================ screening
def test_sanctions_flag_holds_then_refund_is_immediate(L):
    L.llm(screen="FLAG:wl-1")
    pid = L.pay(100); L.to_screened(pid)
    assert L.state(pid) == HELD and L.info(pid)["hold_reason"] == "flag:wl-1"
    L.tx(L.mallory, "claim_refund", [pid], ok=False, why="only payer")
    L.tx(L.alice, "claim_refund", [pid])
    assert L.state(pid) == REFUNDED and L.totals()["escrowed"] == 0
    L.tx(L.alice, "claim_refund", [pid], ok=False, why="not refundable")


@pytest.mark.parametrize("answer", ["UNCLEAR", "FLAG:wl-404", "MAYBE", "clear?"])
def test_anything_not_clearly_clear_holds(L, answer):
    L.llm(screen=answer)
    pid = L.pay(); L.to_screened(pid)
    assert L.state(pid) == HELD


def test_empty_watchlist_never_clears(raw):
    raw.setup(watchlist=False)
    pid = raw.pay(); raw.to_screened(pid)
    assert raw.state(pid) == HELD and raw.info(pid)["hold_reason"] == "no_watchlist"


def test_screening_is_cached_until_watchlist_changes(L):
    p1 = L.pay(100, remittance="a"); L.to_screened(p1)
    L.llm(screen="FLAG:wl-1")                              # would hold, but the CLEAR verdict is cached
    p2 = L.pay(100, remittance="b"); L.to_screened(p2)
    assert L.state(p2) == SCREENED
    L.tx(L.admin, "add_watchlist_entry", ["wl-2", "Evil Corp", "KP", ""])               # version bump
    p3 = L.pay(100, remittance="c"); L.to_screened(p3)
    assert L.state(p3) == HELD                             # re-screened under the new list


def test_beneficiary_flag_holds_and_restores_invoice(L):
    pid = L.pay(100); L.to_matched(pid)
    assert L.committed("inv-1") == 100
    L.llm(screen="FLAG:wl-1")
    L.warp(1)
    L.tx(L.relayer, "screen_beneficiary", [pid])
    assert L.state(pid) == HELD
    L.tx(L.alice, "claim_refund", [pid])
    assert L.committed("inv-1") == 0


# ============================================================ matching
@pytest.mark.parametrize("answer", ["NONE", "inv-99", "garbage"])
def test_bad_match_answers_become_unmatched_and_refundable(L, answer):
    L.llm(match=answer)
    pid = L.pay(); L.to_matched(pid)
    assert L.state(pid) == UNMATCHED and L.committed("inv-1") == 0
    L.tx(L.alice, "claim_refund", [pid])
    assert L.state(pid) == REFUNDED


def test_reference_squatting_cannot_redirect_money(L):
    L.tx(L.mallory, "register_identity", ["Mallory Trading", "US"])
    L.tx(L.mallory, "create_invoice", ["INV-2026-001", 1000])                       # inv-2, same ref
    L.llm(match="inv-2")                                   # even a fooled LLM cannot pick it
    L.warp(10)
    pid = L.pay(100); L.to_matched(pid)
    assert L.state(pid) == UNMATCHED and L.committed("inv-2") == 0


def test_overfill_protection(L):
    p1 = L.pay(600, remittance="a"); p2 = L.pay(400, remittance="b"); p3 = L.pay(1, remittance="c")
    for p in (p1, p2, p3):
        L.to_screened(p)
    for p in (p1, p2, p3):
        L.tx(L.relayer, "match", [p])
    assert (L.state(p1), L.state(p2), L.state(p3)) == (MATCHED, MATCHED, UNMATCHED)
    assert L.committed("inv-1") == 1000


def test_cancel_blocked_while_committed(L):
    pid = L.pay(100); L.to_matched(pid)
    L.tx(L.carol, "cancel_invoice", ["inv-1"], ok=False, why="committed")
    L.tx(L.mallory, "cancel_invoice", ["inv-1"], ok=False, why="only creditor")


# ============================================================ refunds & timeouts
def test_judge_timeout_refund(L):
    pid = L.pay(100)
    L.tx(L.alice, "claim_refund", [pid], ok=False, why="timeout")
    L.warp(JUDGE_TIMEOUT + 60)
    L.tx(L.alice, "claim_refund", [pid])
    assert L.state(pid) == REFUNDED


def test_cleared_payment_is_not_refundable_use_dispute(L):
    pid = L.pay(100); L.to_cleared(pid)
    L.warp(30 * DAY)
    L.tx(L.alice, "claim_refund", [pid], ok=False, why="not refundable")


# ============================================================ disputes
def test_dispute_for_payer_refunds_and_reopens_invoice(L):
    pid = L.pay(100); L.to_cleared(pid)
    dep = L.open_dispute(pid)
    assert L.state(pid) == DISPUTED and L.totals()["deposits_total"] == dep
    L.tx(L.relayer, "settle", [pid], ok=False, why="bad state")
    L.warp(RESPONSE_WINDOW + 60)
    L.tx(L.relayer, "decide", [pid])                                                    # mock says PAYER
    assert L.state(pid) == REFUNDED and L.committed("inv-1") == 0
    assert L.totals() == {"escrowed": 0, "deposits_total": 0, "payments": 1, "invoices": 1}


def test_dispute_for_creditor_after_both_sides_heard(L):
    L.llm(dispute="CREDITOR")
    pid = L.pay(100); L.to_cleared(pid); L.open_dispute(pid)
    L.tx(L.relayer, "decide", [pid], ok=False, why="response window")
    L.tx(L.mallory, "submit_evidence", [pid, "hi"], ok=False, why="not a party")
    L.tx(L.carol, "submit_evidence", [pid, "delivered on the 3rd"])
    L.tx(L.relayer, "decide", [pid])
    assert L.state(pid) == SETTLED and L.committed("inv-1") == 100
    assert L.totals()["escrowed"] == 0 and L.totals()["deposits_total"] == 0


def test_dispute_gates(L):
    pid = L.pay(100); L.to_cleared(pid)
    L.tx(L.alice, "open_dispute", [pid, "e"], value=MIN_DEPOSIT - 1, ok=False, why="deposit must equal")
    L.tx(L.mallory, "open_dispute", [pid, "e"], value=MIN_DEPOSIT, ok=False, why="only payer")
    L.warp(CHALLENGE_WINDOW + 60)
    L.tx(L.alice, "open_dispute", [pid, "e"], value=MIN_DEPOSIT, ok=False, why="window closed")


def test_unclear_rounds_end_in_split_deadlock(L):
    L.llm(dispute="NONE")
    pid = L.pay(100); L.to_cleared(pid); L.open_dispute(pid)
    L.warp(RESPONSE_WINDOW + 60)
    L.tx(L.relayer, "decide", [pid]); L.tx(L.relayer, "decide", [pid])
    assert L.state(pid) == DISPUTED
    L.tx(L.relayer, "decide", [pid])
    assert L.state(pid) == REFUNDED and L.committed("inv-1") == 50     # the creditor keeps the half it received
    assert L.totals()["escrowed"] == 0 and L.totals()["deposits_total"] == 0


def test_force_deadlock_when_no_verdict_ever_arrives(L):
    pid = L.pay(100); L.to_cleared(pid); L.open_dispute(pid)
    L.tx(L.mallory, "force_deadlock", [pid], ok=False, why="deadline")
    L.warp(DISPUTE_DEADLINE + 60)
    L.tx(L.mallory, "force_deadlock", [pid])
    assert L.state(pid) == REFUNDED
    assert L.totals()["escrowed"] == 0 and L.totals()["deposits_total"] == 0
    L.tx(L.mallory, "force_deadlock", [pid], ok=False, why="bad state")


# ============================================================ routing safety
def test_only_payer_or_beneficiary_ever_matters(L):
    """Bystanders can poke every permissionless entry point; the outcome never changes in their favour."""
    pid = L.pay(100); L.to_cleared(pid)
    L.tx(L.mallory, "claim_refund", [pid], ok=False, why="only payer")
    L.tx(L.mallory, "decide", [pid], ok=False, why="dispute is closed")
    L.tx(L.mallory, "force_deadlock", [pid], ok=False, why="bad state")
    L.tx(L.mallory, "submit_evidence", [pid, "x"], ok=False, why="dispute is closed")
    L.warp(CHALLENGE_WINDOW + 60)
    L.tx(L.mallory, "settle", [pid])                       # anyone may trigger; only the beneficiary is paid
    assert L.state(pid) == SETTLED
    assert json.loads(L.read("payment_info", [pid]))["beneficiary"].lower() == L.carol.address.lower()
