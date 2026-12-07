"""Direct-mode harness for ClearLane (single contract).

Direct mode runs the contract's real Python code in-process. The only things replaced are
the outgoing transfer (`_send`, recorded) and LLM calls (`vm.mock_llm`). Everything else —
state machine, accounting, consensus-token handling, validator functions — is the real code.
"""
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("GENVM_VERSION", "v0.6.0-rc17")   # reproducible SDK for direct mode

ROOT = Path(__file__).resolve().parent.parent.parent
T0 = int(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc).timestamp())
DAY = 24 * 3600
RECEIVED, SCREENED, UNMATCHED, MATCHED, HELD, CLEARED, DISPUTED, SETTLED, REFUNDED = range(9)
FOR_CREDITOR, FOR_PAYER, DEADLOCK = 1, 2, 3


class Lane:
    def __init__(self, vm, deploy):
        try:
            deploy(str(Path(__file__).parent / "_prime_contract.py"))   # makes the SDK importable
        except ValueError:
            pass                                                         # "no contract class": expected
        import genlayer as gl
        self.gl = gl
        self.vm = vm
        self.sent = []
        self.total_in = 0
        self.warp(0)
        self.as_("admin")
        self.c = deploy(str(ROOT / "contracts" / "clearlane.py"))
        self.K = sys.modules["_contract_clearlane"]
        self.K._send = self._send
        self.P = dict(self.K.DEFAULT_POLICY)        # policy of payments registered from now on
        self.llm()

    # ---- environment
    def A(self, name):
        return self.gl.Address(hashlib.sha256(name.encode()).digest()[:20])

    def as_(self, name, value=0):
        self.vm.sender = self.A(name)
        self.vm.value = value

    def warp(self, seconds_from_t0):
        """Virtual clock. The contract reads the TRANSACTION datetime (gl.message.raw['datetime']);
        gltest's direct-mode warp only patches datetime.now, so the message field is set here too."""
        iso = dt.datetime.fromtimestamp(T0 + seconds_from_t0, dt.timezone.utc).isoformat().replace("+00:00", "Z")
        self.vm.warp(iso)
        msg = sys.modules.get("genlayer.message")
        if msg is not None and isinstance(getattr(msg, "raw", None), dict):
            msg.raw["datetime"] = iso
        self._iso = iso

    def _send(self, to, amount):
        if amount <= 0:
            return
        self.sent.append((str(to), int(amount)))

    def paid_to(self, who):
        return sum(a for t, a in self.sent if t == str(self.A(who)))

    def total_sent(self):
        return sum(a for _, a in self.sent)

    # ---- LLM routing (first matching mock wins)
    def llm(self, screen="CLEAR", match="inv-1", dispute="PAYER"):
        self.vm.clear_mocks()
        self.vm.mock_llm(r"sanctions screening engine", screen)
        self.vm.mock_llm(r"payment-matching engine", match)
        self.vm.mock_llm(r"dispute arbitrator", dispute)

    # ---- scenario building blocks
    def identity(self, who, name=None, cc="US"):
        self.as_(who)
        self.c.register_identity(name or f"{who.capitalize()} Holdings", cc)

    def watch(self, eid="wl-1", name="Ivan Petrov", cc="RU"):
        self.as_("admin")
        self.c.add_watchlist_entry(eid, name, cc, "test entry")

    def invoice(self, creditor="carol", amount=1000, ref="INV-2026-001"):
        self.as_(creditor)
        return self.c.create_invoice(ref, amount)

    def pay(self, amount=100, payer="alice", beneficiary="carol", remittance="Pay INV-2026-001"):
        self.as_(payer, amount)
        pid = self.c.register_payment(self.A(beneficiary), remittance)
        self.vm.value = 0
        self.total_in += amount
        return pid

    def info(self, pid):
        return json.loads(self.c.payment_info(pid))

    def st(self, pid):
        return self.info(pid)["state"]

    def totals(self):
        return json.loads(self.c.totals())

    def to_screened(self, pid):
        self.as_("relayer"); self.c.screen_originator(pid)

    def to_matched(self, pid):
        self.to_screened(pid)
        self.as_("relayer"); self.c.match(pid)

    def to_cleared(self, pid):
        self.to_matched(pid)
        self.as_("relayer"); self.c.screen_beneficiary(pid)

    def set_policy(self, **kw):
        """Admin policy update (affects payments registered AFTERWARDS only)."""
        new = dict(self.P)
        new.update(kw)
        who = self.vm.sender
        self.as_("admin")
        self.c.update_policy(new["judge_timeout"], new["challenge_window"], new["response_window"],
                             new["dispute_deadline"], new["min_deposit"], new["deposit_bps"],
                             new["deadlock_payer_bps"])
        self.vm.sender = who
        self.P = new

    def deposit_for(self, pid):
        return int(self.c.required_deposit(pid))

    def dispute(self, pid, deposit=None, who="alice", evidence="goods never arrived"):
        dep = self.deposit_for(pid) if deposit is None else deposit
        self.as_(who, dep)
        self.c.open_dispute(pid, evidence)
        self.vm.value = 0
        self.total_in += dep
        return dep

    def conserved(self):
        t = self.totals()
        assert self.total_in == self.total_sent() + t["escrowed"] + t["deposits_total"], (
            self.total_in, self.total_sent(), t)


@pytest.fixture
def raw(direct_vm, direct_deploy):
    """Deployed contract, nothing registered."""
    return Lane(direct_vm, direct_deploy)


@pytest.fixture
def L(raw):
    """Ready scenario: watchlist entry, identities alice (payer) / carol (creditor), invoice inv-1 = 1000."""
    raw.watch()
    raw.identity("alice", "Alice Ltd", "GB")
    raw.identity("carol", "Carol Corp", "DE")
    raw.invoice()
    return raw
