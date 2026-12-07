"""Integration scenarios for the review fixes (D1, S1..S4, D3, D5, policy, admin rotation)."""
import json
import pytest
from conftest import *


def test_d1_deadlock_keeps_the_creditor_share_in_the_invoice_accounting(L):
    pid = L.pay(100); L.to_cleared(pid); L.open_dispute(pid)
    L.warp(DISPUTE_DEADLINE + 60)
    L.tx(L.mallory, "force_deadlock", [pid])
    assert L.state(pid) == REFUNDED
    assert L.info(pid)["consumed"] == 50 and L.committed("inv-1") == 50
    big = L.pay(951, remittance="Invoice INV-2026-001 big")                 # only 950 can still be paid
    L.to_matched(big)
    assert L.state(big) == UNMATCHED
    ok = L.pay(950, remittance="Invoice INV-2026-001 rest"); L.to_matched(ok)
    assert L.state(ok) == MATCHED and L.committed("inv-1") == 1000


def test_s1_time_is_the_transaction_datetime(L):
    L.warp(1234)
    pid = L.pay(100)
    assert L.info(pid)["received_at"] == int(T0.timestamp()) + 1234


def test_s2_creditor_freezes_the_refund_by_clearing_in_time(L):
    pid = L.pay(100); L.to_matched(pid)
    L.warp(JUDGE_TIMEOUT - 60)
    L.tx(L.carol, "screen_beneficiary", [pid])
    assert L.state(pid) == CLEARED
    L.warp(10 * DAY)
    L.tx(L.alice, "claim_refund", [pid], ok=False, why="not refundable")


def test_s3_rescreen_resumes_a_held_payment_after_the_list_changed(L):
    L.llm(screen="FLAG:wl-1")
    pid = L.pay(100); L.to_screened(pid)
    assert L.state(pid) == HELD
    L.tx(L.relayer, "rescreen", [pid], ok=False, why="watchlist unchanged")
    L.tx(L.admin, "deactivate_watchlist_entry", ["wl-1"])
    L.tx(L.admin, "add_watchlist_entry", ["wl-2", "Evil Corp", "KP", ""])
    L.llm(screen="CLEAR")
    L.tx(L.relayer, "rescreen", [pid])
    assert L.state(pid) == SCREENED
    L.tx(L.relayer, "match", [pid]); L.tx(L.relayer, "screen_beneficiary", [pid])
    assert L.state(pid) == CLEARED


def test_s3_still_flagged_stays_held_and_refunds(L):
    L.llm(screen="FLAG:wl-1")
    pid = L.pay(100); L.to_screened(pid)
    L.tx(L.admin, "add_watchlist_entry", ["wl-2", "Evil Corp", "KP", ""])
    L.tx(L.relayer, "rescreen", [pid])                                        # judged again: still flagged
    assert L.state(pid) == HELD
    L.tx(L.alice, "claim_refund", [pid])
    assert L.state(pid) == REFUNDED


def test_s4_deactivation_frees_a_watchlist_slot(raw):
    raw.tx(raw.admin, "add_watchlist_entry", ["e0", "Some Name", "US", ""])
    raw.tx(raw.admin, "deactivate_watchlist_entry", ["e0"])
    raw.tx(raw.admin, "add_watchlist_entry", ["e0", "Some Name", "US", ""], ok=False, why="entry exists")
    assert raw.read("watchlist_version") == 2


def test_d5_party_retries_a_failed_match_bystander_cannot(L):
    L.llm(match="NONE")
    pid = L.pay(); L.to_matched(pid)
    assert L.state(pid) == UNMATCHED
    L.llm(match="inv-1")
    L.tx(L.mallory, "match", [pid], ok=False, why="only a party")
    L.tx(L.alice, "match", [pid])
    assert L.state(pid) == MATCHED and L.committed("inv-1") == 100


def test_d5_attempts_are_capped_and_refund_survives(L):
    L.llm(match="NONE")
    pid = L.pay(); L.to_matched(pid)
    L.tx(L.carol, "match", [pid]); L.tx(L.alice, "match", [pid])
    L.tx(L.alice, "match", [pid], ok=False, why="no match attempts left")
    L.tx(L.alice, "claim_refund", [pid])
    assert L.state(pid) == REFUNDED


def test_d3_deposit_must_be_exact(L):
    pid = L.pay(1000); L.to_cleared(pid)
    assert L.deposit_for(pid) == 50
    L.tx(L.alice, "open_dispute", [pid, "e"], value=49, ok=False, why="deposit must equal")
    L.tx(L.alice, "open_dispute", [pid, "e"], value=51, ok=False, why="deposit must equal")
    L.tx(L.alice, "open_dispute", [pid, "e"], value=50)
    assert L.state(pid) == DISPUTED


def test_policy_update_bounds_and_snapshot(L):
    L.tx(L.mallory, "update_policy", [300, 600, 120, 900, 10, 500, 5000], ok=False, why="only admin")
    L.set_policy(judge_timeout=59, ok=False, why="judge_timeout")
    L.set_policy(deposit_bps=99, ok=False, why="deposit_bps")
    old = L.pay(100, remittance="old")
    L.set_policy(judge_timeout=300, challenge_window=600, response_window=120, dispute_deadline=900)
    new = L.pay(100, remittance="new")
    info = json.loads(L.read("policy_info"))
    assert info["version"] == 2 and info["policy"]["challenge_window"] == 600
    assert L.info(old)["policy_version"] == 1 and L.info(new)["policy_version"] == 2
    L.warp(301)
    L.tx(L.alice, "claim_refund", [new])                                      # short policy on the new payment
    L.tx(L.alice, "claim_refund", [old], ok=False, why="judge timeout not reached")   # not retroactive


def test_short_policy_runs_the_full_flow_in_minutes(L):
    L.set_policy(judge_timeout=300, challenge_window=600, response_window=120, dispute_deadline=900)
    pid = L.pay(100); L.to_cleared(pid)
    L.warp(601)
    L.tx(L.relayer, "settle", [pid])
    assert L.state(pid) == SETTLED


def test_admin_rotation_is_two_step(L):
    L.tx(L.mallory, "propose_admin", [L.bob.address], ok=False, why="only admin")
    L.tx(L.admin, "propose_admin", [L.bob.address])
    L.tx(L.mallory, "accept_admin", [], ok=False, why="not the pending admin")
    L.tx(L.bob, "accept_admin", [])
    L.tx(L.admin, "add_watchlist_entry", ["x", "Some Name", "US", ""], ok=False, why="only admin")
    L.tx(L.bob, "add_watchlist_entry", ["x", "Some Name", "US", ""])


def test_payment_log_trail(L):
    pid = L.pay(100); L.to_cleared(pid)
    assert [e[0] for e in L.info(pid)["log"]] == [RECEIVED, SCREENED, MATCHED, CLEARED]


def test_addresses_are_accepted_in_any_encoding(L):
    """The Studio UI may send an address in any spelling; the contract normalises it."""
    for form in (L.alice.address, L.alice.address.lower(), L.alice.address[2:], "0x" + L.alice.address[2:].upper()):
        assert json.loads(L.read("identity_info", [form]))["name"] == "Alice Ltd"
    pid_before = L.totals()["payments"]
    L.tx(L.alice, "register_payment", [L.carol.address.lower(), "Payment for invoice INV-2026-001"], value=100)
    pid = f"pay-{pid_before + 1}"
    assert L.info(pid)["beneficiary"].lower() == L.carol.address.lower()
    L.tx(L.alice, "register_payment", ["not-an-address", "x"], value=100, ok=False, why="invalid address")
