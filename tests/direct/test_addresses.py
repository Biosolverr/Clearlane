"""Address arguments arrive in different encodings depending on the UI / client. Before this fix an address
in anything but one exact spelling silently missed the identity ("unknown identity"), and the UI only
showed a generic "Error getting the contract state"."""
import json
import pytest
from conftest import *


def forms(L, who):
    a = L.A(who)
    s = str(a)
    return {"Address": a, "checksum": s, "lowercase": s.lower(), "uppercase-hex": "0x" + s[2:].upper(),
            "no-0x": s[2:], "no-0x-lower": s[2:].lower(), "bytes": a.as_bytes, "padded": f"  {s}  "}


@pytest.mark.parametrize("form", ["Address", "checksum", "lowercase", "uppercase-hex", "no-0x",
                                  "no-0x-lower", "bytes", "padded"])
def test_identity_info_accepts_every_encoding(L, form):
    assert json.loads(L.c.identity_info(forms(L, "alice")[form]))["name"] == "Alice Ltd"


@pytest.mark.parametrize("form", ["Address", "checksum", "lowercase", "uppercase-hex", "no-0x", "bytes"])
def test_screen_info_accepts_every_encoding(L, form):
    pid = L.pay(); L.to_screened(pid)
    assert json.loads(L.c.screen_info(forms(L, "alice")[form]))["verdict"] == "CLEAR"


@pytest.mark.parametrize("form", ["Address", "checksum", "lowercase", "uppercase-hex", "no-0x", "bytes"])
def test_register_payment_beneficiary_any_encoding_same_identity(L, form):
    L.as_("alice", 100)
    pid = L.c.register_payment(forms(L, "carol")[form], "Payment for invoice INV-2026-001")
    L.vm.value = 0; L.total_in += 100
    assert L.info(pid)["beneficiary"] == str(L.A("carol"))          # always the canonical key
    L.to_matched(pid)
    assert L.st(pid) == MATCHED and L.info(pid)["invoice_id"] == "inv-1"


@pytest.mark.parametrize("junk", ["", "0x", "0x1234", "not-an-address", "0x" + "g" * 40, "0x" + "a" * 39,
                                  "0x" + "a" * 41, b"short", b"\x00" * 21])
def test_garbage_addresses_are_rejected_clearly(L, junk):
    with L.vm.expect_revert("invalid address"):
        L.c.identity_info(junk)
    L.as_("alice", 10)
    with L.vm.expect_revert("invalid address"):
        L.c.register_payment(junk, "x")
    assert L.totals()["escrowed"] == 0


def test_unregistered_but_well_formed_address_is_unknown_not_invalid(L):
    with L.vm.expect_revert("unknown identity"):
        L.c.identity_info("0x" + "ab" * 20)


@pytest.mark.parametrize("form", ["checksum", "lowercase", "no-0x", "bytes"])
def test_propose_admin_any_encoding(L, form):
    L.as_("admin"); L.c.propose_admin(forms(L, "bob")[form])
    L.as_("bob"); L.c.accept_admin()
    L.as_("bob"); L.c.add_watchlist_entry("x", "Some Name", "US", "")
    L.as_("admin")
    with L.vm.expect_revert("only admin"):
        L.c.add_watchlist_entry("y", "Some Name", "US", "")
