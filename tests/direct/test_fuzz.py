"""Randomized model check: random action sequences (including hostile callers, wrong order,
garbage/adversarial LLM answers and time jumps) with invariants asserted after EVERY step.

A failing seed is printed so the sequence can be replayed deterministically."""
import json
import random
import pytest
from conftest import *

PAYERS = ["alice", "bob"]
CREDITORS = ["carol", "dave"]
ACTORS = PAYERS + CREDITORS + ["mallory", "relayer", "admin"]
TERMINAL = (SETTLED, REFUNDED)
STATS = {'states': {}, 'disputes': 0, 'deadlocks': 0, 'seeds': 0, 'rescreens': 0, 'partial_consumed': 0}
SEEDS = range(100)
STEPS = 140


def setup(L):
    L.watch("wl-1", "Ivan Petrov", "RU")
    for who, name in (("alice", "Alice Ltd"), ("bob", "Bob Inc"), ("carol", "Carol Corp"), ("dave", "Dave LLC")):
        L.identity(who, name, "GB")
    L.invoice("carol", 700, "C-1")
    L.invoice("dave", 900, "D-1")


def check_invariants(L, deposits, seen_terminal, trace):
    t = L.totals()
    n, inv_n = t["payments"], t["invoices"]
    pays = {f"pay-{i}": L.info(f"pay-{i}") for i in range(1, n + 1)}
    ctx = f"\ntrace: {trace[-8:]}"
    # 1 conservation: every unit that came in is out, escrowed or held as a dispute deposit
    assert L.total_in == L.total_sent() + t["escrowed"] + t["deposits_total"], "conservation" + ctx
    # 2 escrow == payments that have not left the contract
    assert t["escrowed"] == sum(p["amount"] for p in pays.values() if p["state"] not in TERMINAL), "escrow" + ctx
    # 3 deposits == currently disputed payments
    assert t["deposits_total"] == sum(L.c.deposit_info(k) for k in pays), "deposits" + ctx
    # 4 invoice accounting: committed = live matched payments + what the creditor actually CONSUMED
    #   (settled amount / creditor share of a DEADLOCK split); only refunded value is ever released.
    #   Catches "accounting drifted away from what was paid out" (the DEADLOCK double-pay bug).
    for i in range(1, inv_n + 1):
        iid = f"inv-{i}"
        expect = sum((p["consumed"] if p["state"] in TERMINAL else p["amount"])
                     for p in pays.values() if p["invoice_id"] == iid)
        assert L.c.committed_of(iid) == expect, f"committed {iid}" + ctx
        assert expect <= json.loads(L.c.invoice_info(iid))["amount"], f"overfill {iid}" + ctx
    for p in pays.values():
        assert 0 <= p["consumed"] <= p["amount"], "consumed out of range" + ctx
    # 5 terminal states are final
    for k, p in pays.items():
        if k in seen_terminal:
            assert p["state"] == seen_terminal[k], f"terminal state changed {k}" + ctx
        elif p["state"] in TERMINAL:
            seen_terminal[k] = p["state"]
    # 6 value only ever reaches a payer or a beneficiary of a real payment: bystanders get nothing
    allowed = {p["payer"] for p in pays.values()} | {p["beneficiary"] for p in pays.values()}
    for to, _ in L.sent:
        assert to in allowed, "payout to a non-party" + ctx
    assert L.paid_to("mallory") == 0 and L.paid_to("relayer") == 0 and L.paid_to("admin") == 0, "bystander paid" + ctx
    # 7 a payment is paid out at most once: total_sent never exceeds amounts + deposits of finished payments
    cap = sum(p["amount"] for p in pays.values() if p["state"] in TERMINAL) + sum(deposits.get(k, 0) for k, p in pays.items() if p["state"] in TERMINAL)
    assert L.total_sent() <= cap, "paid out more than finished payments" + ctx
    # 8 ledger == payouts, per address: what each party was paid equals what the records say it is owed
    exp, got = {}, {}
    for k, p in pays.items():
        if p["state"] not in TERMINAL:
            continue
        dep = deposits.get(k, 0)
        outcome = None
        if dep:
            note = p["log"][-1][2]
            outcome = int(note.split(":")[1]) if note.startswith("dispute:") else None
        exp[p["beneficiary"]] = exp.get(p["beneficiary"], 0) + p["consumed"] + (dep if outcome in (FOR_CREDITOR, DEADLOCK) else 0)
        exp[p["payer"]] = exp.get(p["payer"], 0) + (p["amount"] - p["consumed"]) + (dep if outcome == FOR_PAYER else 0)
    for to, a in L.sent:
        got[to] = got.get(to, 0) + a
    assert {k: v for k, v in exp.items() if v} == {k: v for k, v in got.items() if v}, "ledger != payouts" + ctx


@pytest.mark.parametrize("seed", SEEDS)
def test_random_walk_keeps_invariants(raw, seed):
    L = raw
    rnd = random.Random(seed)
    setup(L)
    deposits, seen_terminal, trace = {}, {}, []
    clock = 0
    for step in range(STEPS):
        n = L.totals()["payments"]
        inv_n = L.totals()["invoices"]
        # mostly-correct, sometimes adversarial LLM answers (so deep states are reachable AND stressed)
        pid = f"pay-{rnd.randint(1, n)}" if n else "pay-1"
        good_inv = "NONE"
        if n:
            ben = L.info(pid)["beneficiary"]
            for i in range(1, inv_n + 1):
                if json.loads(L.c.invoice_info(f"inv-{i}"))["creditor"] == ben:
                    good_inv = f"inv-{i}"
        noisy = rnd.random() < 0.25
        L.llm(screen=rnd.choice(["FLAG:wl-1", "UNCLEAR", "garbage", ""]) if noisy else "CLEAR",
              match=rnd.choice([f"inv-{rnd.randint(1, inv_n + 2)}", "NONE", "x"]) if noisy else good_inv,
              dispute=rnd.choice(["PAYER", "CREDITOR", "NONE", "huh"]))
        action = rnd.choice(["pay", "pay", "advance", "advance", "advance", "advance", "screen_o", "match",
                             "screen_b", "settle", "refund", "dispute", "evidence", "decide", "deadlock",
                             "invoice", "cancel", "watch", "unwatch", "warp", "warp", "warp", "rescreen", "rescreen",
                             "policy"])
        who = rnd.choice(ACTORS)
        ok, label = True, action
        try:
            if action == "pay":
                amt = rnd.choice([1, 50, 100, 300, 700])
                payer, ben = rnd.choice(PAYERS + ["mallory"]), rnd.choice(CREDITORS + ["alice"])
                L.as_(payer, amt)
                L.c.register_payment(L.A(ben), rnd.choice(["C-1", "D-1", "rent", "INV"]))
                L.total_in += amt
                label = f"pay {amt} {payer}->{ben}"
            elif action == "invoice":
                L.as_(rnd.choice(CREDITORS + ["mallory"])); L.c.create_invoice(f"R{step}", rnd.choice([100, 500, 900]), 0)
            elif action == "cancel":
                L.as_(who); L.c.cancel_invoice(f"inv-{rnd.randint(1, inv_n)}")
            elif action == "watch":
                L.as_("admin"); L.c.add_watchlist_entry(f"w{step}", "Some Person", "FR", "")
            elif action == "unwatch":
                L.as_("admin"); L.c.deactivate_watchlist_entry(rnd.choice(["wl-1", f"w{rnd.randint(0, step)}"]))
            elif action == "advance":
                st = L.st(pid)
                L.as_("relayer")
                if st == RECEIVED:
                    L.c.screen_originator(pid)
                elif st == SCREENED:
                    L.c.match(pid)
                elif st == MATCHED:
                    L.c.screen_beneficiary(pid)
                elif st == HELD:
                    L.c.rescreen(pid)
                elif st == UNMATCHED:
                    L.as_("alice" if L.info(pid)["payer"] == str(L.A("alice")) else "bob"); L.c.match(pid)
                elif st == CLEARED:
                    if rnd.random() < 0.4:
                        dep = L.deposit_for(pid)
                        L.as_("alice" if L.info(pid)["payer"] == str(L.A("alice")) else "bob", dep)
                        L.c.open_dispute(pid, "evidence")
                        L.total_in += dep
                        deposits[pid] = dep
                    else:
                        clock += L.info(pid)["policy"]["challenge_window"] + 1; L.warp(clock)
                        L.as_("relayer"); L.c.settle(pid)
                elif st == DISPUTED:
                    clock += L.info(pid)["policy"]["response_window"] + 1; L.warp(clock)
                    L.as_("relayer"); L.c.decide(pid)
                label = f"advance {pid}@{st}"
            elif action == "rescreen":
                before = L.st(pid)
                L.as_("relayer"); L.c.rescreen(pid)
                STATS["rescreens"] += 1 if before == HELD and L.st(pid) != HELD else 0
                label = f"rescreen {pid}"
            elif action == "policy":
                L.as_("admin")
                rw = rnd.choice([60, 300, DAY])
                L.c.update_policy(rnd.choice([60, 600, DAY]), rnd.choice([60, 600, 3 * DAY]), rw,
                                  rw + rnd.choice([60, 900, 7 * DAY]), rnd.choice([1, 10]),
                                  rnd.choice([100, 500, 2000]), rnd.choice([0, 5000, 10000]))
                label = "policy"
            elif action == "warp":
                clock += rnd.choice([60, 3600, DAY, 2 * DAY, 4 * DAY, 8 * DAY]); L.warp(clock)
            elif action == "dispute":
                p = L.info(pid)
                dep = rnd.choice([L.deposit_for(pid), L.deposit_for(pid), L.deposit_for(pid) + 1, 1])
                L.as_(rnd.choice([p["payer"] and "alice", "bob", who]), dep)
                L.c.open_dispute(pid, "evidence")
                L.total_in += dep
                deposits[pid] = dep
                L.as_("admin")
            else:
                L.as_(who)
                {"screen_o": lambda: L.c.screen_originator(pid), "match": lambda: L.c.match(pid),
                 "screen_b": lambda: L.c.screen_beneficiary(pid), "settle": lambda: L.c.settle(pid),
                 "refund": lambda: L.c.claim_refund(pid), "evidence": lambda: L.c.submit_evidence(pid, "text"),
                 "decide": lambda: L.c.decide(pid), "deadlock": lambda: L.c.force_deadlock(pid)}[action]()
        except Exception:
            ok = False                       # a revert is a legal outcome; invariants must still hold
        trace.append(f"{step}:{label}{'' if ok else ' (reverted)'}")
        L.vm.value = 0
        try:
            check_invariants(L, deposits, seen_terminal, trace)
        except AssertionError as e:
            raise AssertionError(f"seed={seed} step={step}: {e}")
    # coverage bookkeeping: which states did this walk actually reach?
    for i in range(1, L.totals()["payments"] + 1):
        st = L.st(f"pay-{i}")
        STATS["states"][st] = STATS["states"].get(st, 0) + 1
    STATS["disputes"] += len(deposits)
    for i in range(1, L.totals()["payments"] + 1):
        pp = L.info(f"pay-{i}")
        if pp["state"] in TERMINAL and 0 < pp["consumed"] < pp["amount"]:
            STATS["partial_consumed"] += 1
    STATS["seeds"] += 1


def test_zz_fuzz_is_not_vacuous():
    """Guard: the random walks must actually reach the deep states, otherwise the invariants prove nothing."""
    if STATS["seeds"] < len(SEEDS):
        pytest.skip("run the whole file to evaluate coverage")
    for st in (HELD, UNMATCHED, CLEARED, DISPUTED, SETTLED, REFUNDED):
        assert STATS["states"].get(st, 0) > 0, f"state {st} never reached: {STATS}"
    assert STATS["disputes"] > 5, STATS
    assert STATS["rescreens"] > 0, f"rescreen never resumed a HELD payment: {STATS}"
    assert STATS["partial_consumed"] > 0, f"DEADLOCK split never reached: {STATS}"
