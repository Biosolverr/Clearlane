"""One test group per item of the external review (S1..S5, D1..D5, policy, admin, trail)."""
import json
import pytest
import datetime as dt
from conftest import *


# ============================================================ S1: transaction datetime, not a host clock
def test_s1_time_comes_from_the_transaction_datetime(L):
    L.warp(1234)
    pid = L.pay(100)
    assert L.info(pid)["received_at"] == T0 + 1234
    inv = json.loads(L.c.invoice_info("inv-1"))
    assert inv["created_at"] == T0                              # created before the warp
    L.warp(5000)
    L.as_("relayer"); L.c.screen_originator(pid)
    assert L.info(pid)["updated_at"] == T0 + 5000


def test_s1_host_clock_is_ignored(L):
    """datetime.now() and the message datetime DISAGREE: the contract must follow the message
    (a host clock would differ per validator and make transactions non-deterministic)."""
    import sys
    L.warp(1000)                                                 # datetime.now() -> T0+1000 (and message)
    msg = sys.modules["genlayer.message"]
    msg.raw["datetime"] = (dt.datetime.fromtimestamp(T0 + 5000, dt.timezone.utc)
                           .isoformat().replace("+00:00", "Z"))  # the transaction says T0+5000
    pid = L.pay(100)
    assert L.info(pid)["received_at"] == T0 + 5000


# ============================================================ D1: DEADLOCK keeps the creditor's consumed share
def _deadlock(L, bps=None):
    if bps is not None:
        L.set_policy(deadlock_payer_bps=bps)
    pid = L.pay(100); L.to_cleared(pid); L.dispute(pid)
    L.warp(L.P["dispute_deadline"] + 1); L.as_("relayer"); L.c.force_deadlock(pid)
    return pid


def test_d1_deadlock_reopens_only_the_refunded_half(L):
    pid = _deadlock(L)
    assert L.info(pid)["consumed"] == 50 and L.c.committed_of("inv-1") == 50
    # invoice = 1000, creditor already holds 50 of it: only 950 can still be paid
    big = L.pay(951, remittance="big")
    L.to_matched(big)
    assert L.st(big) == UNMATCHED
    ok = L.pay(950, remittance="rest"); L.to_matched(ok)
    assert L.st(ok) == MATCHED and L.c.committed_of("inv-1") == 1000


def test_d1_creditor_can_never_receive_more_than_the_invoice(L):
    pid = _deadlock(L)
    rest = L.pay(950, remittance="rest"); L.to_cleared(rest)
    L.warp(L.P["dispute_deadline"] + L.P["challenge_window"] + 10)
    L.as_("relayer"); L.c.settle(rest)
    received_for_invoice = 50 + 950                             # deadlock share + the settled rest (deposit excluded)
    assert L.paid_to("carol") - L.deposit_for(pid) == received_for_invoice <= 1000
    L.conserved()


@pytest.mark.parametrize("bps,consumed", [(0, 100), (5000, 50), (10000, 0)])
def test_d1_consumed_follows_the_split(L, bps, consumed):
    pid = _deadlock(L, bps)
    assert L.info(pid)["consumed"] == consumed and L.c.committed_of("inv-1") == consumed
    L.conserved()


def test_d1_consumed_after_settle_refund_and_dispute_outcomes(L):
    s = L.pay(100, remittance="a"); L.to_cleared(s)
    L.warp(L.P["challenge_window"] + 1); L.as_("relayer"); L.c.settle(s)
    assert L.info(s)["consumed"] == 100
    r = L.pay(100, remittance="b"); L.to_matched(r)
    L.warp(L.P["challenge_window"] + 1 + L.P["judge_timeout"] + 5)          # absolute virtual time
    L.as_("alice"); L.c.claim_refund(r)
    assert L.info(r)["consumed"] == 0
    assert L.c.committed_of("inv-1") == 100                     # only the settled payment is consumed


# ============================================================ S2: CLEARED is final; the creditor can freeze the refund
def test_s2_creditor_freezes_the_refund_by_clearing(L):
    pid = L.pay(100); L.to_matched(pid)
    L.warp(L.P["judge_timeout"] - 5)
    L.as_("carol"); L.c.screen_beneficiary(pid)                 # the creditor (a party) clears it in time
    assert L.st(pid) == CLEARED
    L.warp(10 * DAY)
    L.as_("alice")
    with L.vm.expect_revert("not refundable"):
        L.c.claim_refund(pid)


def test_s2_matched_refund_is_only_stall_recovery(L):
    pid = L.pay(100); L.to_matched(pid)
    L.as_("alice")
    with L.vm.expect_revert("judge timeout not reached"):
        L.c.claim_refund(pid)
    L.warp(L.P["judge_timeout"] + 1)
    L.c.claim_refund(pid)
    assert L.st(pid) == REFUNDED


# ============================================================ S3: rescreen out of HELD
def _held(L, who="alice"):
    L.llm(screen="FLAG:wl-1")
    pid = L.pay(100); L.to_screened(pid)
    assert L.st(pid) == HELD
    return pid


def test_s3_false_positive_removed_then_payment_resumes(L):
    pid = _held(L)
    L.as_("relayer")
    with L.vm.expect_revert("watchlist unchanged"):
        L.c.rescreen(pid)                                       # nothing changed yet
    L.as_("admin"); L.c.deactivate_watchlist_entry("wl-1")
    L.watch("wl-2", "Evil Corp", "KP")
    L.llm(screen="CLEAR")
    L.as_("relayer"); L.c.rescreen(pid)                         # permissionless
    assert L.st(pid) == SCREENED and L.info(pid)["hold_reason"] == ""
    L.c.match(pid); L.c.screen_beneficiary(pid)
    assert L.st(pid) == CLEARED


def test_s3_still_flagged_stays_held_and_can_refund(L):
    pid = _held(L)
    L.watch("wl-2", "Evil Corp", "KP")                          # list changed, subject still flagged
    L.llm(screen="FLAG:wl-1")
    L.as_("relayer"); L.c.rescreen(pid)
    assert L.st(pid) == HELD and L.info(pid)["hold_reason"] == "flag:wl-1"
    L.as_("relayer")
    with L.vm.expect_revert("watchlist unchanged"):
        L.c.rescreen(pid)                                       # no re-roll without a new list version
    L.as_("alice"); L.c.claim_refund(pid)
    assert L.st(pid) == REFUNDED


def test_s3_beneficiary_hold_resumes_to_cleared_and_keeps_accounting(L):
    pid = L.pay(100); L.to_matched(pid)
    L.llm(screen="FLAG:wl-1")
    L.as_("relayer"); L.c.screen_beneficiary(pid)
    assert L.st(pid) == HELD and L.c.committed_of("inv-1") == 100
    L.watch("wl-2", "Evil Corp", "KP"); L.llm(screen="CLEAR")
    L.warp(50)
    L.as_("relayer"); L.c.rescreen(pid)
    assert L.st(pid) == CLEARED and L.info(pid)["cleared_at"] == T0 + 50
    assert L.c.committed_of("inv-1") == 100


def test_s3_no_watchlist_hold_resumes_once_a_list_exists(raw):
    raw.identity("alice", "Alice Ltd", "GB"); raw.identity("carol", "Carol Corp", "DE"); raw.invoice()
    pid = raw.pay(); raw.to_screened(pid)
    assert raw.st(pid) == HELD and raw.info(pid)["hold_reason"] == "no_watchlist"
    raw.watch("wl-1", "Ivan Petrov", "RU"); raw.llm(screen="CLEAR")
    raw.as_("relayer"); raw.c.rescreen(pid)
    assert raw.st(pid) == SCREENED


def test_s3_rescreen_needs_a_held_payment(L):
    pid = L.pay(100)
    L.as_("relayer")
    with L.vm.expect_revert("not HELD"):
        L.c.rescreen(pid)


# ============================================================ S4: watchlist counts ACTIVE entries
def test_s4_deactivation_frees_a_slot_and_ids_are_never_reused(raw):
    raw.as_("admin")
    for i in range(50):
        raw.c.add_watchlist_entry(f"e{i}", "Some Name", "US", "")
    with raw.vm.expect_revert("watchlist full"):
        raw.c.add_watchlist_entry("extra", "Some Name", "US", "")
    raw.c.deactivate_watchlist_entry("e7")
    raw.c.add_watchlist_entry("fresh", "Fresh Name", "US", "")           # the freed slot is usable
    with raw.vm.expect_revert("entry exists"):
        raw.c.add_watchlist_entry("e7", "Some Name", "US", "")            # an id is never reused
    for i in range(0, 50, 2):                                             # lifetime total is not capped
        raw.c.deactivate_watchlist_entry(f"e{i}")
        raw.c.add_watchlist_entry(f"n{i}", "Another Name", "US", "")
    assert raw.c.watchlist_version() > 50


def test_s4_snapshot_contains_only_active_entries(L):
    L.watch("wl-2", "Removed Person", "FR")
    L.as_("admin"); L.c.deactivate_watchlist_entry("wl-2")
    seen = []
    L.vm._match_llm_mock = lambda p: (seen.append(p), "CLEAR")[1]
    pid = L.pay(); L.to_screened(pid)
    assert "Ivan Petrov" in seen[0] and "Removed Person" not in seen[0]


# ============================================================ D5: bounded retries of match, by a party only
def test_d5_party_can_retry_a_failed_match(L):
    L.llm(match="NONE")
    pid = L.pay(); L.to_matched(pid)
    assert L.st(pid) == UNMATCHED
    L.llm(match="inv-1")
    L.as_("mallory")
    with L.vm.expect_revert("only a party"):
        L.c.match(pid)                                          # a bystander cannot re-roll someone's refund
    L.as_("alice"); L.c.match(pid)
    assert L.st(pid) == MATCHED and L.c.committed_of("inv-1") == 100


def test_d5_beneficiary_may_retry_too_and_attempts_are_capped(L):
    L.llm(match="NONE")
    pid = L.pay(); L.to_matched(pid)                            # attempt 1
    L.as_("carol"); L.c.match(pid)                              # attempt 2
    L.as_("alice"); L.c.match(pid)                              # attempt 3
    assert L.info(pid)["match_attempts"] == 3
    with L.vm.expect_revert("no match attempts left"):
        L.c.match(pid)
    L.c.claim_refund(pid)                                       # the refund path is never lost
    assert L.st(pid) == REFUNDED


def test_d5_only_screened_or_unmatched_can_match(L):
    pid = L.pay(); L.to_matched(pid)
    L.as_("alice")
    with L.vm.expect_revert("not SCREENED"):
        L.c.match(pid)                                          # already MATCHED


# ============================================================ D3: exact deposit
def test_d3_required_deposit_view_and_exact_equality(L):
    pid = L.pay(1000 - 0); L.to_cleared(pid)
    assert L.c.required_deposit(pid) == 50
    L.as_("alice", 49)
    with L.vm.expect_revert("must equal"):
        L.c.open_dispute(pid, "e")
    L.as_("alice", 51)
    with L.vm.expect_revert("must equal"):
        L.c.open_dispute(pid, "e")
    L.as_("alice", 50); L.c.open_dispute(pid, "e")
    assert L.c.deposit_info(pid) == 50


# ============================================================ policy engine
def test_policy_defaults_and_info(raw):
    info = json.loads(raw.c.policy_info())
    assert info["version"] == 1 and info["policy"] == raw.K.DEFAULT_POLICY
    assert "challenge_window" in info["bounds"]


def test_policy_update_admin_only_bumps_version(raw):
    raw.as_("mallory")
    with raw.vm.expect_revert("only admin"):
        raw.c.update_policy(300, 600, 120, 900, 10, 500, 5000)
    raw.set_policy(judge_timeout=300, challenge_window=600, response_window=120, dispute_deadline=900)
    info = json.loads(raw.c.policy_info())
    assert info["version"] == 2 and info["policy"]["challenge_window"] == 600


@pytest.mark.parametrize("kw,msg", [
    (dict(judge_timeout=59), "judge_timeout"), (dict(judge_timeout=8 * DAY), "judge_timeout"),
    (dict(challenge_window=59), "challenge_window"), (dict(challenge_window=31 * DAY), "challenge_window"),
    (dict(response_window=59), "response_window"), (dict(dispute_deadline=100), "dispute_deadline"),
    (dict(min_deposit=0), "min_deposit"), (dict(deposit_bps=99), "deposit_bps"),
    (dict(deposit_bps=5001), "deposit_bps"), (dict(deadlock_payer_bps=10001), "deadlock_payer_bps"),
    (dict(response_window=3600, dispute_deadline=3600 + 59), "exceed response_window"),
])
def test_policy_sanity_bounds(raw, kw, msg):
    new = dict(raw.P); new.update(kw)
    raw.as_("admin")
    with raw.vm.expect_revert(msg):
        raw.c.update_policy(new["judge_timeout"], new["challenge_window"], new["response_window"],
                            new["dispute_deadline"], new["min_deposit"], new["deposit_bps"],
                            new["deadlock_payer_bps"])
    assert json.loads(raw.c.policy_info())["version"] == 1


def test_policy_change_never_alters_payments_in_flight(L):
    old = L.pay(100, remittance="old")
    L.set_policy(judge_timeout=60, challenge_window=60, response_window=60, dispute_deadline=200)
    new = L.pay(100, remittance="new")
    assert L.info(old)["policy_version"] == 1 and L.info(new)["policy_version"] == 2
    assert L.info(old)["policy"]["judge_timeout"] == DAY and L.info(new)["policy"]["judge_timeout"] == 60
    L.warp(61)
    L.as_("alice")
    L.c.claim_refund(new)                                       # short policy applies to the new payment ...
    with L.vm.expect_revert("judge timeout not reached"):
        L.c.claim_refund(old)                                   # ... and NOT retroactively to the old one


def test_policy_short_windows_run_the_whole_flow_in_minutes(L):
    L.set_policy(judge_timeout=300, challenge_window=600, response_window=120, dispute_deadline=900)
    pid = L.pay(100); L.to_cleared(pid)
    L.warp(601); L.as_("relayer"); L.c.settle(pid)
    assert L.st(pid) == SETTLED


# ============================================================ admin rotation (two-step)
def test_admin_rotation_two_step(L):
    L.as_("mallory")
    with L.vm.expect_revert("only admin"):
        L.c.propose_admin(L.A("mallory"))
    L.as_("admin"); L.c.propose_admin(L.A("bob"))
    L.as_("mallory")
    with L.vm.expect_revert("not the pending admin"):
        L.c.accept_admin()
    L.as_("admin"); L.c.add_watchlist_entry("still-admin", "Some Name", "US", "")   # until accepted
    L.as_("bob"); L.c.accept_admin()
    L.as_("admin")
    with L.vm.expect_revert("only admin"):
        L.c.add_watchlist_entry("old-admin", "Some Name", "US", "")
    L.as_("bob"); L.c.add_watchlist_entry("new-admin", "Some Name", "US", "")
    with L.vm.expect_revert("not the pending admin"):
        L.c.accept_admin()                                       # one-shot


# ============================================================ audit trail
def test_payment_log_records_every_transition(L):
    pid = L.pay(100); L.to_cleared(pid)
    L.warp(L.P["challenge_window"] + 1); L.as_("relayer"); L.c.settle(pid)
    states = [e[0] for e in L.info(pid)["log"]]
    assert states == [RECEIVED, SCREENED, MATCHED, CLEARED, SETTLED]
    assert [e[2] for e in L.info(pid)["log"]][2] == "inv-1"


def test_no_due_at_field_anymore(L):
    assert "due_at" not in json.loads(L.c.invoice_info("inv-1"))


# ============================================================ policy snapshot covers EVERY field
def test_policy_snapshot_protects_every_field_of_a_payment_in_flight(L):
    """Register under the default policy, then change EVERY field. The payment must keep behaving by its own
    snapshot: windows, deposit and deadlock split."""
    pid = L.pay(1000)                                           # default policy: 3d window, 5% deposit, 50/50
    L.to_cleared(pid)
    L.set_policy(judge_timeout=60, challenge_window=60, response_window=60, dispute_deadline=200,
                 min_deposit=1, deposit_bps=100, deadlock_payer_bps=10000)
    # challenge_window: still 3 days for this payment
    L.warp(61); L.as_("relayer")
    with L.vm.expect_revert("challenge window open"):
        L.c.settle(pid)
    # deposit: still 5% (50), not the new 1%
    assert L.c.required_deposit(pid) == 50
    L.as_("alice", 10)
    with L.vm.expect_revert("deposit must equal"):
        L.c.open_dispute(pid, "e")
    L.dispute(pid, 50)
    # response_window: still 24h for this payment (130s is past the NEW 60s window, far short of the old 24h)
    L.warp(130); L.as_("relayer")
    with L.vm.expect_revert("response window open"):
        L.c.decide(pid)
    # dispute_deadline: still 7 days
    L.warp(400)                                                 # past the NEW 200s deadline, far short of 7 days
    with L.vm.expect_revert("deadline not reached"):
        L.c.force_deadlock(pid)
    L.warp(7 * DAY + 400)
    L.c.force_deadlock(pid)
    # deadlock split: still 50/50 (not the new 100% refund)
    assert L.paid_to("alice") == 500 and L.info(pid)["consumed"] == 500
    L.conserved()
