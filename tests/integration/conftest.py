"""gltest integration harness for ClearLane (run against Studio / localnet).

    gltest tests/integration -v -s            # or: pytest tests/integration -v -s

What it uses (all public gltest API):
  * accounts      : gltest.create_accounts, funded via the `sim_fundAccount` RPC
  * LLM mocks     : mock validators in the per-transaction `transaction_context`
                    (prompt substrings -> canned answers), so results are deterministic
  * time          : `genvm_datetime` in the per-transaction `transaction_context`
                    (a virtual clock; no real waiting for the 3-day challenge window)
  * assertions    : gltest.assertions.tx_execution_succeeded

Everything is deterministic: validators answer from the mocks, never from a real LLM.
"""
import datetime as dt
import json
import os

import pytest
from gltest import create_accounts, get_contract_factory, get_gl_client, get_validator_factory
from gltest.assertions import tx_execution_succeeded

T0 = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
DAY = 24 * 3600
RECEIVED, SCREENED, UNMATCHED, MATCHED, HELD, CLEARED, DISPUTED, SETTLED, REFUNDED = range(9)
STATE_NAMES = ["RECEIVED", "SCREENED", "UNMATCHED", "MATCHED", "HELD", "CLEARED", "DISPUTED", "SETTLED", "REFUNDED"]

# policy constants (mirror contracts/clearlane.py)
JUDGE_TIMEOUT = DAY
CHALLENGE_WINDOW = 3 * DAY
RESPONSE_WINDOW = DAY
DISPUTE_DEADLINE = 7 * DAY
MIN_DEPOSIT = 10

# prompt substrings that identify each judgment (unique in the contract's prompts)
SCREEN_KEY = "sanctions screening engine"
MATCH_KEY = "payment-matching engine"
DISPUTE_KEY = "dispute arbitrator"


# ---- fees (Studio v0.123+ rejects deploys/writes that carry no fee distribution) ----
# Sized like the docs' developer preset; raise via env if a write runs out of budget, or generate
# a measured profile with:  gltest tests/integration --fee-profile fee-profile.json
FEE_ESTIMATE_OPTIONS = {
    "leaderTimeunitsAllocation": int(os.environ.get("CLEARLANE_LEADER_TU", "100")),
    "validatorTimeunitsAllocation": int(os.environ.get("CLEARLANE_VALIDATOR_TU", "200")),
    "totalMessageFees": 0,          # ClearLane emits no child transactions
    "rotations": [1],
}
WAIT_UNTIL = "finalized" if os.environ.get("CLEARLANE_WAIT_FINALIZED") == "1" else None
_fee_warned = []


def fee_preset():
    """{"distribution": ..., "feeValue": ...} from a live estimate, or None on a node without fees."""
    try:
        est = get_gl_client().estimate_transaction_fees(FEE_ESTIMATE_OPTIONS)
        return {"distribution": est["distribution"], "feeValue": est["feeValue"]}
    except Exception as exc:                       # pre-v0.123 node / simulator without fee support
        if not _fee_warned:
            _fee_warned.append(1)
            print(f"[clearlane] fee estimate unavailable ({str(exc)[:80]}); sending without fees")
        return None


def rpc(method, params):
    return get_gl_client().provider.make_request(method=method, params=params)


def status_ok(receipt) -> bool:
    """Protocol status must be ACCEPTED or FINALIZED (skipped if the node does not expose it)."""
    try:
        name = receipt["status_name"] if isinstance(receipt, dict) else receipt.status_name
    except Exception:
        return True
    return name is None or str(name).upper() in ("ACCEPTED", "FINALIZED")


def revert_text(receipt):
    """The contract's revert message (leader stderr), or None if the node does not expose it."""
    try:
        data = receipt["consensus_data"] if isinstance(receipt, dict) else receipt.consensus_data
        leader = data["leader_receipt"][0]
        return str(leader["genvm_result"]["stderr"])
    except Exception:
        return None


def iso(seconds_from_t0: int) -> str:
    return (T0 + dt.timedelta(seconds=seconds_from_t0)).isoformat().replace("+00:00", "Z")


class Lane:
    """One freshly deployed ClearLane plus named, funded accounts and a virtual clock."""

    def __init__(self):
        (self.admin, self.alice, self.bob, self.carol,
         self.mallory, self.relayer) = create_accounts(6)
        for acct in (self.admin, self.alice, self.bob, self.carol, self.mallory, self.relayer):
            rpc("sim_fundAccount", [acct.address, 10**20])
        self.c = get_contract_factory(contract_file_path="clearlane.py").deploy(
            args=[], account=self.admin, fees=fee_preset(), wait_until=WAIT_UNTIL)
        self.now = 0                                   # virtual clock, seconds from T0
        self.screen, self.match, self.dispute_answer = "CLEAR", "inv-1", "PAYER"

    # ---------------------------------------------------------------- plumbing
    def llm(self, screen=None, match=None, dispute=None):
        if screen is not None:
            self.screen = screen
        if match is not None:
            self.match = match
        if dispute is not None:
            self.dispute_answer = dispute

    def _context(self):
        mock = {"nondet_exec_prompt": {SCREEN_KEY: self.screen, MATCH_KEY: self.match,
                                       DISPUTE_KEY: self.dispute_answer},
                "eq_principle_prompt_comparative": {}, "eq_principle_prompt_non_comparative": {}}
        validators = get_validator_factory().batch_create_mock_validators(count=5, mock_llm_response=mock)
        return {"validators": [v.to_dict() for v in validators], "genvm_datetime": iso(self.now)}

    def warp(self, seconds: int):
        self.now += seconds

    def tx(self, who, method, args=None, value=0, ok=True, why=None):
        """Submit a transaction. ok=False asserts a revert; `why` additionally asserts the revert
        message contains that text (so a revert for the WRONG reason fails the test)."""
        receipt = getattr(self.c.connect(who), method)(args=args or []).transact(
            value=value, fees=fee_preset(), wait_until=WAIT_UNTIL, transaction_context=self._context())
        # status AND execution result are both checked (an ACCEPTED tx can still be a contract revert)
        succeeded = tx_execution_succeeded(receipt) and status_ok(receipt)
        assert succeeded == ok, f"{method} by {who.address[:8]} expected {'success' if ok else 'revert'}, got {'success' if succeeded else 'revert'}"
        if not ok and why is not None:
            err = revert_text(receipt)
            if err is not None:
                assert why in err, f"{method} reverted, but with {err!r}; expected {why!r}"
        return receipt

    def read(self, method, args=None):
        return getattr(self.c, method)(args=args or []).call()

    # ---------------------------------------------------------------- views
    def info(self, pid):
        return json.loads(self.read("payment_info", [pid]))

    def state(self, pid):
        return self.info(pid)["state"]

    def totals(self):
        return json.loads(self.read("totals"))

    def committed(self, iid):
        return int(self.read("committed_of", [iid]))

    # ---------------------------------------------------------------- scenario steps
    def setup(self, watchlist=True, invoice_amount=1000):
        if watchlist:
            self.tx(self.admin, "add_watchlist_entry", ["wl-1", "Ivan Petrov", "RU", "test entry"])
        self.tx(self.alice, "register_identity", ["Alice Ltd", "GB"])
        self.tx(self.bob, "register_identity", ["Bob Inc", "US"])
        self.tx(self.carol, "register_identity", ["Carol Corp", "DE"])
        self.tx(self.carol, "create_invoice", ["INV-2026-001", invoice_amount])

    def pay(self, amount=100, payer=None, beneficiary=None, remittance="Pay INV-2026-001"):
        payer = payer or self.alice
        beneficiary = beneficiary or self.carol
        n_before = self.totals()["payments"]
        self.tx(payer, "register_payment", [beneficiary.address, remittance], value=amount)
        pid = f"pay-{n_before + 1}"
        assert self.totals()["payments"] == n_before + 1
        return pid

    def to_screened(self, pid):
        self.tx(self.relayer, "screen_originator", [pid])

    def to_matched(self, pid):
        self.to_screened(pid)
        self.tx(self.relayer, "match", [pid])

    def to_cleared(self, pid):
        self.to_matched(pid)
        self.tx(self.relayer, "screen_beneficiary", [pid])

    def deposit_for(self, pid):
        return int(self.read("required_deposit", [pid]))

    def set_policy(self, judge_timeout=JUDGE_TIMEOUT, challenge_window=CHALLENGE_WINDOW,
                   response_window=RESPONSE_WINDOW, dispute_deadline=DISPUTE_DEADLINE,
                   min_deposit=MIN_DEPOSIT, deposit_bps=500, deadlock_payer_bps=5000, ok=True, why=None):
        return self.tx(self.admin, "update_policy",
                       [judge_timeout, challenge_window, response_window, dispute_deadline,
                        min_deposit, deposit_bps, deadlock_payer_bps], ok=ok, why=why)

    def open_dispute(self, pid, who=None, evidence="goods never arrived"):
        dep = self.deposit_for(pid)
        self.tx(who or self.alice, "open_dispute", [pid, evidence], value=dep)
        return dep


@pytest.fixture
def L():
    lane = Lane()
    lane.setup()
    return lane


@pytest.fixture
def raw():
    return Lane()
