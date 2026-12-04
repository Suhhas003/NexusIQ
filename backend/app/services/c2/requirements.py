"""Registry of supported decision types and the evidence each one requires.

Every requirement is either a **hard gate** (the decision model cannot run honestly without it; a failure makes the
request INSUFFICIENT) or a **soft** check (missing it adds a caveat; the request is at best CONDITIONAL). Hard gates are
never folded into a weighted score.

`acquirable` says whether the item can be obtained by asking for it (a phone call to the supplier, a stock count),
with an assumed cost in rupees and lead time in days. Acquisition costs are planning assumptions of this prototype,
shown with every result; they are not measured values.
"""

from dataclasses import dataclass

DECISION_TYPES: dict[str, dict] = {
    "inventory_replenishment": {
        "label": "Inventory replenishment",
        "description": "How much of one SKU to order now, given demand, stock, supplier lead time and terms, and "
                       "the minimum cash reserve.",
        "scope": ["sku"],
        "voi": True,
    },
    "promotion_evaluation": {
        "label": "Promotion evaluation",
        "description": "Whether the data can support estimating a price promotion's effect on one SKU and its "
                       "substitute and complement (the causal analysis itself arrives in Milestone 5).",
        "scope": ["sku"],
        "voi": False,
    },
}

RECOMMENDED_ACTIONS = ("PROCEED", "REQUEST_INFORMATION", "CONSERVATIVE_ALTERNATIVES", "ABSTAIN")
READINESS = ("READY", "CONDITIONAL", "INSUFFICIENT")


@dataclass(frozen=True)
class Requirement:
    key: str
    label: str
    hard: bool
    dimension: str  # coverage | completeness | freshness | consistency | provenance
    acquirable: bool
    cost: float = 0.0  # rupees, assumption
    days: int = 0  # days to obtain, assumption
    action: str = ""  # what to ask for


REQUIREMENTS: dict[str, list[Requirement]] = {
    "inventory_replenishment": [
        Requirement("reconciliation", "Current reconciliation run", True, "consistency", True, 0, 0,
                    "Run reconciliation on the committed data"),
        Requirement("product_master", "Product cost and price", True, "completeness", True, 100, 1,
                    "Add the SKU's unit cost and price to the product master"),
        Requirement("demand_history", "Demand history", True, "coverage", False),
        Requirement("on_hand", "Current on-hand stock", True, "freshness", True, 500, 1,
                    "Count the SKU's stock on hand"),
        Requirement("supplier", "Supplier for this SKU", True, "completeness", True, 100, 1,
                    "Name the supplier that will fill this order"),
        Requirement("lead_time", "Supplier lead time", True, "provenance", True, 200, 2,
                    "Ask the supplier to confirm the lead time"),
        Requirement("payment_terms", "Supplier payment terms", True, "provenance", True, 200, 2,
                    "Ask the supplier to confirm the payment terms"),
        Requirement("cash_position", "Cash balance and minimum reserve", True, "freshness", True, 100, 1,
                    "Provide today's cash balance and the minimum cash reserve"),
        Requirement("supplier_capacity", "Supplier capacity", False, "completeness", True, 200, 2,
                    "Ask the supplier for weekly capacity"),
        Requirement("open_commitments", "Open payables and receivables", False, "completeness", True, 100, 1,
                    "Upload open supplier and customer invoices"),
    ],
    "promotion_evaluation": [
        Requirement("reconciliation", "Current reconciliation run", True, "consistency", True, 0, 0,
                    "Run reconciliation on the committed data"),
        Requirement("product_master", "Product cost and price", True, "completeness", True, 100, 1,
                    "Add the SKU's unit cost and price to the product master"),
        Requirement("demand_history", "Demand history", True, "coverage", False),
        Requirement("price_variation", "Weeks with and without a discount", True, "coverage", False),
        Requirement("related_products", "Substitute and complement mapping", False, "completeness", True, 100, 1,
                    "Name the SKU's substitute and complement products"),
    ],
}

# Freshness limits (days between the snapshot date and the decision date)
FRESH_DAYS = 7  # within this, fresh
STALE_LIMIT_DAYS = 30  # beyond this, too old to use

MIN_HISTORY_WEEKS = 4  # below: abstain (more history cannot be requested)
RECOMMENDED_HISTORY_WEEKS = 8
MIN_OBSERVATIONS = 3  # observed lead times / invoices needed to use a derived value

# User-supplied evidence accepted per item, with plausible ranges
SUBMITTABLE: dict[str, dict] = {
    "lead_time_days": {"item": "lead_time", "label": "Lead time (days)", "min": 0, "max": 365},
    "payment_terms_days": {"item": "payment_terms", "label": "Payment terms (days)", "min": 0, "max": 365},
    "on_hand_qty": {"item": "on_hand", "label": "Stock on hand (units)", "min": 0, "max": 10_000_000},
    "cash_balance": {"item": "cash_position", "label": "Cash balance", "min": -1e12, "max": 1e12},
    "min_cash_reserve": {"item": "cash_position", "label": "Minimum cash reserve", "min": 0, "max": 1e12},
    "supplier_capacity_per_week": {"item": "supplier_capacity", "label": "Supplier capacity (units/week)",
                                   "min": 0, "max": 10_000_000},
}


def requirement(decision_type: str, key: str) -> Requirement:
    return next(r for r in REQUIREMENTS[decision_type] if r.key == key)
