"""Demonstration credit-history profiles (decision D4).

Synthetic aggregate sets for the application form, so an analyst never types
the 82 raw history aggregates. Every value is invented for demonstration: no
row comes from the competition data. Values were chosen inside the ranges the
model saw in training, so scoring them reports no out-of-range inputs.

A profile is **copied** into an application's history snapshot on submission;
editing a profile later never changes a stored application.
"""

from __future__ import annotations

from typing import Any, Dict, List

SCHEMA_VERSION = "1.0.0"  # feature contract version these aggregates follow

HISTORY_FIELDS: List[str] = [
    "BURO_COUNT", "BURO_ACTIVE_COUNT", "BURO_CLOSED_COUNT", "BURO_OVERDUE_COUNT", "BURO_CREDIT_SUM_TOTAL",
    "BURO_CREDIT_SUM_MAX", "BURO_DEBT_SUM_TOTAL", "BURO_LIMIT_SUM_TOTAL", "BURO_OVERDUE_SUM_TOTAL",
    "BURO_MAX_OVERDUE_MAX", "BURO_DAY_OVERDUE_MAX", "BURO_PROLONG_SUM", "BURO_DAYS_CREDIT_MAX",
    "BURO_DAYS_CREDIT_MIN", "BURO_DAYS_CREDIT_MEAN", "BURO_ANNUITY_SUM", "BURO_UTILISATION",
    "BURO_OVERDUE_RATIO", "BURO_ACTIVE_RATIO", "BB_MONTHS_COUNT", "BB_DELINQUENT_RATE",
    "BB_DELINQUENT_MONTHS", "BB_SEVERITY_MAX", "BB_SEVERITY_MEAN", "BB_MONTHS_BALANCE_MIN", "PREV_COUNT",
    "PREV_APPROVED_COUNT", "PREV_REFUSED_COUNT", "PREV_CANCELLED_COUNT", "PREV_GRANT_RATIO_MEAN",
    "PREV_GRANT_RATIO_MIN", "PREV_AMT_CREDIT_MEAN", "PREV_AMT_CREDIT_MAX", "PREV_AMT_ANNUITY_MEAN",
    "PREV_DOWN_PAYMENT_RATE_MEAN", "PREV_DAYS_DECISION_MAX", "PREV_DAYS_DECISION_MIN", "PREV_CNT_PAYMENT_MEAN",
    "PREV_REFUSED_RATE", "PREV_APPROVED_RATE", "INS_COUNT", "INS_LOAN_COUNT", "INS_LATE_RATE", "INS_LATE_COUNT",
    "INS_UNDERPAID_RATE", "INS_DPD_MEAN", "INS_DPD_MAX", "INS_DPD_SUM", "INS_DBD_MEAN", "INS_PAYMENT_RATIO_MEAN",
    "INS_PAYMENT_RATIO_MIN", "INS_PAYMENT_DIFF_MEAN", "INS_PAYMENT_DIFF_MAX", "INS_AMT_PAYMENT_SUM",
    "INS_DAYS_INSTALMENT_MAX", "INS_LATE_RATE_12M", "INS_DPD_MAX_12M", "INS_COUNT_12M", "INS_LATE_TREND",
    "CC_MONTHS_COUNT", "CC_UTILISATION_MEAN", "CC_UTILISATION_MAX", "CC_MIN_ONLY_RATE", "CC_ATM_SHARE_MEAN",
    "CC_BALANCE_MEAN", "CC_BALANCE_MAX", "CC_LIMIT_MEAN", "CC_DRAWINGS_MEAN", "CC_DRAWINGS_CNT_MEAN",
    "CC_RECEIVABLE_MEAN", "CC_DPD_RATE", "CC_DPD_MAX", "CC_DPD_DEF_MAX", "POS_MONTHS_COUNT", "POS_DPD_RATE",
    "POS_DPD_DEF_RATE", "POS_DPD_MAX", "POS_DPD_DEF_MAX", "POS_DPD_MEAN", "POS_COMPLETED_RATE",
    "POS_INSTALMENT_MEAN", "POS_INSTALMENT_FUTURE_MEAN",
]  # fmt: skip


def _blank() -> Dict[str, Any]:
    return {name: None for name in HISTORY_FIELDS}


def _make(**values: Any) -> Dict[str, Any]:
    aggregates = _blank()
    unknown = set(values) - set(aggregates)
    if unknown:
        raise ValueError(f"unknown history fields: {sorted(unknown)}")
    aggregates.update(values)
    return aggregates


_BUREAU_CLEAN = dict(
    BURO_COUNT=6, BURO_ACTIVE_COUNT=2, BURO_CLOSED_COUNT=4, BURO_OVERDUE_COUNT=0,
    BURO_CREDIT_SUM_TOTAL=1_150_000.0, BURO_CREDIT_SUM_MAX=450_000.0, BURO_DEBT_SUM_TOTAL=140_000.0,
    BURO_LIMIT_SUM_TOTAL=0.0, BURO_OVERDUE_SUM_TOTAL=0.0, BURO_MAX_OVERDUE_MAX=0.0, BURO_DAY_OVERDUE_MAX=0,
    BURO_PROLONG_SUM=0, BURO_DAYS_CREDIT_MAX=-260, BURO_DAYS_CREDIT_MIN=-2100, BURO_DAYS_CREDIT_MEAN=-1000.0,
    BURO_ANNUITY_SUM=18_000.0, BURO_UTILISATION=0.12, BURO_OVERDUE_RATIO=0.0, BURO_ACTIVE_RATIO=0.33,
)  # fmt: skip

_PREV_APPROVED = dict(
    PREV_COUNT=5, PREV_APPROVED_COUNT=5, PREV_REFUSED_COUNT=0, PREV_CANCELLED_COUNT=0,
    PREV_GRANT_RATIO_MEAN=1.0, PREV_GRANT_RATIO_MIN=0.95, PREV_AMT_CREDIT_MEAN=130_000.0,
    PREV_AMT_CREDIT_MAX=260_000.0, PREV_AMT_ANNUITY_MEAN=12_500.0, PREV_DOWN_PAYMENT_RATE_MEAN=0.08,
    PREV_DAYS_DECISION_MAX=-240, PREV_DAYS_DECISION_MIN=-1700, PREV_CNT_PAYMENT_MEAN=12.0,
    PREV_REFUSED_RATE=0.0, PREV_APPROVED_RATE=1.0,
)  # fmt: skip

_INSTALMENTS_ON_TIME = dict(
    INS_COUNT=48, INS_LOAN_COUNT=4, INS_LATE_RATE=0.0, INS_LATE_COUNT=0, INS_UNDERPAID_RATE=0.0, INS_DPD_MEAN=0.0,
    INS_DPD_MAX=0, INS_DPD_SUM=0, INS_DBD_MEAN=11.0, INS_PAYMENT_RATIO_MEAN=1.0, INS_PAYMENT_RATIO_MIN=1.0,
    INS_PAYMENT_DIFF_MEAN=0.0, INS_PAYMENT_DIFF_MAX=0.0, INS_AMT_PAYMENT_SUM=520_000.0,
    INS_DAYS_INSTALMENT_MAX=-30, INS_LATE_RATE_12M=0.0, INS_DPD_MAX_12M=0, INS_COUNT_12M=12, INS_LATE_TREND=0.0,
)  # fmt: skip

_CARD_LOW = dict(
    CC_MONTHS_COUNT=30, CC_UTILISATION_MEAN=0.15, CC_UTILISATION_MAX=0.4, CC_MIN_ONLY_RATE=0.05,
    CC_ATM_SHARE_MEAN=0.1, CC_BALANCE_MEAN=18_000.0, CC_BALANCE_MAX=60_000.0, CC_LIMIT_MEAN=150_000.0,
    CC_DRAWINGS_MEAN=2_000.0, CC_DRAWINGS_CNT_MEAN=0.2, CC_RECEIVABLE_MEAN=17_500.0, CC_DPD_RATE=0.0,
    CC_DPD_MAX=0, CC_DPD_DEF_MAX=0,
)  # fmt: skip

_POS_CLEAN = dict(
    POS_MONTHS_COUNT=26, POS_DPD_RATE=0.0, POS_DPD_DEF_RATE=0.0, POS_DPD_MAX=0, POS_DPD_DEF_MAX=0,
    POS_DPD_MEAN=0.0, POS_COMPLETED_RATE=0.1, POS_INSTALMENT_MEAN=12.0, POS_INSTALMENT_FUTURE_MEAN=6.0,
)  # fmt: skip

PROFILES: List[Dict[str, Any]] = [
    {
        "profile_key": "established_clean",
        "label": "Established, clean record",
        "description": (
            "Several years of credit history across other lenders, earlier loans with this lender "
            "repaid on time, and a credit card used lightly."
        ),
        "aggregates": _make(
            **_BUREAU_CLEAN, **_PREV_APPROVED, **_INSTALMENTS_ON_TIME, **_CARD_LOW, **_POS_CLEAN
        ),
    },
    {
        "profile_key": "limited_history",
        "label": "Limited history",
        "description": "A short record: one earlier loan with this lender and a couple of credits elsewhere.",
        "aggregates": _make(
            BURO_COUNT=2,
            BURO_ACTIVE_COUNT=1,
            BURO_CLOSED_COUNT=1,
            BURO_OVERDUE_COUNT=0,
            BURO_CREDIT_SUM_TOTAL=210_000.0,
            BURO_CREDIT_SUM_MAX=135_000.0,
            BURO_DEBT_SUM_TOTAL=60_000.0,
            BURO_LIMIT_SUM_TOTAL=0.0,
            BURO_OVERDUE_SUM_TOTAL=0.0,
            BURO_MAX_OVERDUE_MAX=0.0,
            BURO_DAY_OVERDUE_MAX=0,
            BURO_PROLONG_SUM=0,
            BURO_DAYS_CREDIT_MAX=-180,
            BURO_DAYS_CREDIT_MIN=-640,
            BURO_DAYS_CREDIT_MEAN=-410.0,
            BURO_ANNUITY_SUM=0.0,
            BURO_UTILISATION=0.29,
            BURO_OVERDUE_RATIO=0.0,
            BURO_ACTIVE_RATIO=0.5,
            PREV_COUNT=1,
            PREV_APPROVED_COUNT=1,
            PREV_REFUSED_COUNT=0,
            PREV_CANCELLED_COUNT=0,
            PREV_GRANT_RATIO_MEAN=1.0,
            PREV_GRANT_RATIO_MIN=1.0,
            PREV_AMT_CREDIT_MEAN=70_000.0,
            PREV_AMT_CREDIT_MAX=70_000.0,
            PREV_AMT_ANNUITY_MEAN=7_200.0,
            PREV_DOWN_PAYMENT_RATE_MEAN=0.05,
            PREV_DAYS_DECISION_MAX=-420,
            PREV_DAYS_DECISION_MIN=-420,
            PREV_CNT_PAYMENT_MEAN=12.0,
            PREV_REFUSED_RATE=0.0,
            PREV_APPROVED_RATE=1.0,
            INS_COUNT=10,
            INS_LOAN_COUNT=1,
            INS_LATE_RATE=0.1,
            INS_LATE_COUNT=1,
            INS_UNDERPAID_RATE=0.0,
            INS_DPD_MEAN=0.3,
            INS_DPD_MAX=3,
            INS_DPD_SUM=3,
            INS_DBD_MEAN=8.0,
            INS_PAYMENT_RATIO_MEAN=1.0,
            INS_PAYMENT_RATIO_MIN=1.0,
            INS_PAYMENT_DIFF_MEAN=0.0,
            INS_PAYMENT_DIFF_MAX=0.0,
            INS_AMT_PAYMENT_SUM=72_000.0,
            INS_DAYS_INSTALMENT_MAX=-60,
            INS_LATE_RATE_12M=0.1,
            INS_DPD_MAX_12M=3,
            INS_COUNT_12M=10,
            INS_LATE_TREND=0.0,
        ),
    },
    {
        "profile_key": "recent_late_payments",
        "label": "Recent late payments",
        "description": (
            "Earlier loans with this lender show repeated late instalments in the last year and a "
            "refused application."
        ),
        "aggregates": _make(
            **{**_BUREAU_CLEAN, "BURO_UTILISATION": 0.38, "BURO_DEBT_SUM_TOTAL": 440_000.0},
            PREV_COUNT=5,
            PREV_APPROVED_COUNT=3,
            PREV_REFUSED_COUNT=2,
            PREV_CANCELLED_COUNT=0,
            PREV_GRANT_RATIO_MEAN=0.97,
            PREV_GRANT_RATIO_MIN=0.8,
            PREV_AMT_CREDIT_MEAN=95_000.0,
            PREV_AMT_CREDIT_MAX=180_000.0,
            PREV_AMT_ANNUITY_MEAN=10_300.0,
            PREV_DOWN_PAYMENT_RATE_MEAN=0.02,
            PREV_DAYS_DECISION_MAX=-90,
            PREV_DAYS_DECISION_MIN=-1400,
            PREV_CNT_PAYMENT_MEAN=14.0,
            PREV_REFUSED_RATE=0.4,
            PREV_APPROVED_RATE=0.6,
            INS_COUNT=44,
            INS_LOAN_COUNT=3,
            INS_LATE_RATE=0.27,
            INS_LATE_COUNT=12,
            INS_UNDERPAID_RATE=0.18,
            INS_DPD_MEAN=2.4,
            INS_DPD_MAX=24,
            INS_DPD_SUM=105,
            INS_DBD_MEAN=6.0,
            INS_PAYMENT_RATIO_MEAN=0.93,
            INS_PAYMENT_RATIO_MIN=0.4,
            INS_PAYMENT_DIFF_MEAN=900.0,
            INS_PAYMENT_DIFF_MAX=9_000.0,
            INS_AMT_PAYMENT_SUM=410_000.0,
            INS_DAYS_INSTALMENT_MAX=-20,
            INS_LATE_RATE_12M=0.38,
            INS_DPD_MAX_12M=24,
            INS_COUNT_12M=13,
            INS_LATE_TREND=0.11,
            **_POS_CLEAN,
        ),
    },
    {
        "profile_key": "heavy_credit_use",
        "label": "Heavy use of credit",
        "description": (
            "Many open credits drawn close to their limits, a credit card used near its limit and often "
            "paid at the minimum, with a small overdue amount elsewhere."
        ),
        "aggregates": _make(
            BURO_COUNT=9,
            BURO_ACTIVE_COUNT=6,
            BURO_CLOSED_COUNT=3,
            BURO_OVERDUE_COUNT=1,
            BURO_CREDIT_SUM_TOTAL=2_300_000.0,
            BURO_CREDIT_SUM_MAX=800_000.0,
            BURO_DEBT_SUM_TOTAL=1_950_000.0,
            BURO_LIMIT_SUM_TOTAL=120_000.0,
            BURO_OVERDUE_SUM_TOTAL=6_000.0,
            BURO_MAX_OVERDUE_MAX=12_000.0,
            BURO_DAY_OVERDUE_MAX=0,
            BURO_PROLONG_SUM=0,
            BURO_DAYS_CREDIT_MAX=-60,
            BURO_DAYS_CREDIT_MIN=-1500,
            BURO_DAYS_CREDIT_MEAN=-520.0,
            BURO_ANNUITY_SUM=52_000.0,
            BURO_UTILISATION=0.85,
            BURO_OVERDUE_RATIO=0.003,
            BURO_ACTIVE_RATIO=0.67,
            PREV_COUNT=6,
            PREV_APPROVED_COUNT=5,
            PREV_REFUSED_COUNT=1,
            PREV_CANCELLED_COUNT=0,
            PREV_GRANT_RATIO_MEAN=1.0,
            PREV_GRANT_RATIO_MIN=0.9,
            PREV_AMT_CREDIT_MEAN=150_000.0,
            PREV_AMT_CREDIT_MAX=320_000.0,
            PREV_AMT_ANNUITY_MEAN=14_000.0,
            PREV_DOWN_PAYMENT_RATE_MEAN=0.03,
            PREV_DAYS_DECISION_MAX=-70,
            PREV_DAYS_DECISION_MIN=-1200,
            PREV_CNT_PAYMENT_MEAN=16.0,
            PREV_REFUSED_RATE=0.17,
            PREV_APPROVED_RATE=0.83,
            INS_COUNT=36,
            INS_LOAN_COUNT=4,
            INS_LATE_RATE=0.08,
            INS_LATE_COUNT=3,
            INS_UNDERPAID_RATE=0.06,
            INS_DPD_MEAN=0.6,
            INS_DPD_MAX=9,
            INS_DPD_SUM=22,
            INS_DBD_MEAN=7.0,
            INS_PAYMENT_RATIO_MEAN=0.98,
            INS_PAYMENT_RATIO_MIN=0.7,
            INS_PAYMENT_DIFF_MEAN=200.0,
            INS_PAYMENT_DIFF_MAX=3_000.0,
            INS_AMT_PAYMENT_SUM=380_000.0,
            INS_DAYS_INSTALMENT_MAX=-25,
            INS_LATE_RATE_12M=0.15,
            INS_DPD_MAX_12M=9,
            INS_COUNT_12M=12,
            INS_LATE_TREND=0.07,
            CC_MONTHS_COUNT=40,
            CC_UTILISATION_MEAN=0.82,
            CC_UTILISATION_MAX=1.0,
            CC_MIN_ONLY_RATE=0.7,
            CC_ATM_SHARE_MEAN=0.9,
            CC_BALANCE_MEAN=140_000.0,
            CC_BALANCE_MAX=170_000.0,
            CC_LIMIT_MEAN=170_000.0,
            CC_DRAWINGS_MEAN=30_000.0,
            CC_DRAWINGS_CNT_MEAN=3.5,
            CC_RECEIVABLE_MEAN=138_000.0,
            CC_DPD_RATE=0.03,
            CC_DPD_MAX=1,
            CC_DPD_DEF_MAX=0,
            **_POS_CLEAN,
        ),
    },
    {
        "profile_key": "thin_file",
        "label": "No credit history",
        "description": "No records at other lenders and no earlier products with this lender.",
        "aggregates": _blank(),
    },
]


def profile_rows() -> List[Dict[str, Any]]:
    """Profiles in display order, ready to insert."""
    return [
        {**p, "schema_version": SCHEMA_VERSION, "sort_order": position, "active": True}
        for position, p in enumerate(PROFILES)
    ]
