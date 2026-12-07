import json
import pytest
from conftest import *


# ---------------------------------------------------------------- identity
def test_identity_is_immutable(raw):
    raw.identity("alice", "Alice Ltd", "GB")
    raw.as_("alice")
    with raw.vm.expect_revert("already set"):
        raw.c.register_identity("Totally New Name", "US")        # no re-naming to dodge screening
    assert json.loads(raw.c.identity_info(raw.A("alice")))["name"] == "Alice Ltd"


@pytest.mark.parametrize("name,cc", [("A", "GB"), ("x" * 121, "GB"), ("Alice", "G"), ("Alice", "GBR")])
def test_identity_validation(raw, name, cc):
    raw.as_("alice")
    with raw.vm.expect_revert():
        raw.c.register_identity(name, cc)


# ---------------------------------------------------------------- watchlist
def test_watchlist_admin_unique_bounded_versioned(raw):
    raw.as_("mallory")
    with raw.vm.expect_revert("only admin"):
        raw.c.add_watchlist_entry("w1", "Some Name", "US", "")
    raw.watch("w1")
    assert raw.c.watchlist_version() == 1
    raw.as_("admin")
    with raw.vm.expect_revert("entry exists"):
        raw.c.add_watchlist_entry("w1", "Other Name", "US", "")
    with raw.vm.expect_revert("entry invalid"):
        raw.c.add_watchlist_entry("w2", "N", "US", "")
    for i in range(49):
        raw.c.add_watchlist_entry(f"x{i}", "Some Name", "US", "")
    with raw.vm.expect_revert("watchlist full"):
        raw.c.add_watchlist_entry("last", "Some Name", "US", "")


def test_watchlist_deactivate_rules(raw):
    raw.watch("w1")
    raw.as_("mallory")
    with raw.vm.expect_revert("only admin"):
        raw.c.deactivate_watchlist_entry("w1")
    raw.as_("admin")
    raw.c.deactivate_watchlist_entry("w1")
    assert raw.c.watchlist_version() == 2
    with raw.vm.expect_revert("already inactive"):
        raw.c.deactivate_watchlist_entry("w1")
    with raw.vm.expect_revert("unknown entry"):
        raw.c.deactivate_watchlist_entry("nope")


# ---------------------------------------------------------------- invoices
def test_invoice_needs_identity_and_validates(raw):
    raw.as_("carol")
    with raw.vm.expect_revert("identity"):
        raw.c.create_invoice("R", 100)
    raw.identity("carol")
    raw.as_("carol")
    for args in [("R", 0), ("", 5), ("x" * 65, 5)]:
        with raw.vm.expect_revert():
            raw.c.create_invoice(*args)
    assert raw.c.create_invoice("R", 100) == "inv-1"


def test_cancel_rules(L):
    L.as_("mallory")
    with L.vm.expect_revert("only creditor"):
        L.c.cancel_invoice("inv-1")
    L.as_("carol"); L.c.cancel_invoice("inv-1")
    with L.vm.expect_revert("not open"):
        L.c.cancel_invoice("inv-1")


def test_cancel_blocked_while_payment_committed(L):
    pid = L.pay(); L.to_matched(pid)
    L.as_("carol")
    with L.vm.expect_revert("committed"):
        L.c.cancel_invoice("inv-1")


# ---------------------------------------------------------------- payments intake
def test_register_payment_escrows(L):
    pid = L.pay(100)
    assert pid == "pay-1" and L.st(pid) == RECEIVED
    assert L.totals()["escrowed"] == 100
    L.conserved()


def test_register_payment_validation(L):
    L.identity("dave")
    L.as_("alice", 0)
    with L.vm.expect_revert("no value"):
        L.c.register_payment(L.A("carol"), "x")
    L.as_("alice", 5)
    with L.vm.expect_revert("remittance"):
        L.c.register_payment(L.A("carol"), "")
    with L.vm.expect_revert("remittance"):
        L.c.register_payment(L.A("carol"), "x" * 501)
    with L.vm.expect_revert("must differ"):
        L.c.register_payment(L.A("alice"), "x")
    with L.vm.expect_revert("beneficiary identity"):
        L.c.register_payment(L.A("ghost"), "x")
    L.as_("ghost", 5)
    with L.vm.expect_revert("payer identity"):
        L.c.register_payment(L.A("carol"), "x")
    assert L.totals()["escrowed"] == 0


def test_identical_repeat_payments_are_allowed(L):
    """Recurring payments (same payer/amount/text) must work: no dedup key."""
    a = L.pay(100, remittance="Rent"); b = L.pay(100, remittance="Rent")
    assert (a, b) == ("pay-1", "pay-2")
