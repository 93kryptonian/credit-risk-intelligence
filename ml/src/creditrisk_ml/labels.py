"""Plain-language labels and value formats for model features.

Used by explanations so an analyst sees "Share of past instalments paid late"
rather than ``INS_LATE_RATE``. Labels describe what the input measures; they
make no claim about causes.

``value_kind`` tells a client how to show a value:

* ``score``: a 0-1 score, shown to two decimals;
* ``share``: a 0-1 proportion, shown as a percentage;
* ``ratio``: a ratio that can exceed 1, shown to two decimals;
* ``days_ago``: negative days relative to the application, shown as years;
* ``years``: shown in years;
* ``count``, ``amount``, ``flag``, ``number``.
"""

from __future__ import annotations

from typing import Dict, Tuple

_LABELS: Dict[str, Tuple[str, str]] = {
    # Loan and affordability
    "AMT_CREDIT": ("Loan amount", "amount"),
    "AMT_ANNUITY": ("Instalment amount", "amount"),
    "AMT_GOODS_PRICE": ("Price of goods financed", "amount"),
    "AMT_INCOME_TOTAL": ("Annual income", "amount"),
    "DTI": ("Instalment relative to income", "ratio"),
    "LTI": ("Loan amount relative to income", "ratio"),
    "CREDIT_TERM": ("Instalment as a share of the loan (shorter term = higher)", "share"),
    "GOODS_CREDIT_RATIO": ("Price of goods relative to the loan amount", "ratio"),
    "TOTAL_DEBT_SERVICE_RATIO": ("All instalments relative to income", "ratio"),
    # Applicant
    "DAYS_BIRTH": ("Age (days before application)", "days_ago"),
    "AGE_YEARS": ("Age", "years"),
    "DAYS_EMPLOYED": ("Start of current employment", "days_ago"),
    "EMPLOYED_YEARS": ("Years in current employment", "years"),
    "DAYS_EMPLOYED_ANOM": ("Not in employment (for example retired)", "flag"),
    "EMPLOYED_RATIO": ("Share of life in current employment (computed from age)", "share"),
    "AGE_AT_FIRST_JOB": ("Age when current employment began", "years"),
    "CNT_CHILDREN": ("Number of children", "count"),
    "CNT_FAM_MEMBERS": ("Household size", "count"),
    "CHILDREN_RATIO": ("Children as a share of the household", "share"),
    "INCOME_PER_CAPITA": ("Income per household member", "amount"),
    "INCOME_PER_ADULT": ("Income per adult in the household", "amount"),
    "REGION_RATING_CLIENT": ("Region rating (1-3)", "number"),
    "REGION_RATING_CLIENT_W_CITY": ("Region rating including city (1-3)", "number"),
    "REGION_POPULATION_RELATIVE": ("Relative population of the region", "number"),
    "OWN_CAR_AGE": ("Age of own car", "years"),
    "DAYS_REGISTRATION": ("Time since address registration", "days_ago"),
    "REGISTRATION_YEARS": ("Years since address registration", "years"),
    "DAYS_ID_PUBLISH": ("Time since identity document was issued", "days_ago"),
    "ID_PUBLISH_YEARS": ("Years since identity document was issued", "years"),
    "DAYS_LAST_PHONE_CHANGE": ("Time since phone number changed", "days_ago"),
    "PHONE_CHANGE_YEARS": ("Years since phone number changed", "years"),
    "DOCUMENT_COUNT": ("Supporting documents provided", "count"),
    "CONTACT_COUNT": ("Contact channels provided", "count"),
    "ADDRESS_MISMATCH_SCORE": ("Differences between home, work and registered address", "count"),
    "HOUR_APPR_PROCESS_START": ("Hour the application was started", "number"),
    # External scores
    "EXT_SOURCE_1": ("External credit score 1", "score"),
    "EXT_SOURCE_2": ("External credit score 2", "score"),
    "EXT_SOURCE_3": ("External credit score 3", "score"),
    "EXT_SOURCE_MEAN": ("Average external credit score", "score"),
    "EXT_SOURCE_MIN": ("Lowest external credit score", "score"),
    "EXT_SOURCE_MAX": ("Highest external credit score", "score"),
    "EXT_SOURCE_STD": ("Spread between external credit scores", "score"),
    "EXT_SOURCE_COUNT": ("Number of external credit scores available", "count"),
    # History availability
    "HAS_BUREAU": ("Has credit records at other lenders", "flag"),
    "HAS_BUREAU_BALANCE": ("Has monthly records at other lenders", "flag"),
    "HAS_PREV_APP": ("Has previous applications with this lender", "flag"),
    "HAS_INSTALMENTS": ("Has instalment payment history", "flag"),
    "HAS_CREDIT_CARD": ("Has credit card history", "flag"),
    "HAS_POS_CASH": ("Has point-of-sale loan history", "flag"),
    "HISTORY_SOURCE_COUNT": ("Number of credit history sources", "count"),
    "IS_THIN_FILE": ("No credit history in any source", "flag"),
    # Other lenders (credit bureau)
    "BURO_COUNT": ("Credits at other lenders", "count"),
    "BURO_ACTIVE_COUNT": ("Open credits at other lenders", "count"),
    "BURO_CLOSED_COUNT": ("Closed credits at other lenders", "count"),
    "BURO_ACTIVE_RATIO": ("Share of credits at other lenders still open", "share"),
    "BURO_UTILISATION": ("Share of credit limits used at other lenders", "share"),
    "BURO_OVERDUE_RATIO": ("Overdue amount relative to credit at other lenders", "share"),
    "BURO_OVERDUE_COUNT": ("Overdue credits at other lenders", "count"),
    "BURO_DAYS_CREDIT_MEAN": ("Average time since credits at other lenders were opened", "days_ago"),
    "BURO_DAYS_CREDIT_MAX": ("Time since the most recent credit at another lender", "days_ago"),
    "BURO_DAYS_CREDIT_MIN": ("Time since the oldest credit at another lender", "days_ago"),
    "BURO_MAX_OVERDUE_MAX": ("Largest amount ever overdue at another lender", "amount"),
    "BURO_DAY_OVERDUE_MAX": ("Longest current delay at another lender (days)", "count"),
    "BURO_CREDIT_SUM_TOTAL": ("Total credit at other lenders", "amount"),
    "BURO_DEBT_SUM_TOTAL": ("Total debt at other lenders", "amount"),
    "BURO_ANNUITY_SUM": ("Instalments due to other lenders", "amount"),
    "BB_DELINQUENT_RATE": ("Share of months delinquent at other lenders", "share"),
    "BB_SEVERITY_MAX": ("Worst delinquency level at other lenders", "number"),
    # Previous applications with this lender
    "PREV_COUNT": ("Previous applications", "count"),
    "PREV_APPROVED_COUNT": ("Previous applications approved", "count"),
    "PREV_REFUSED_COUNT": ("Previous applications refused", "count"),
    "PREV_REFUSED_RATE": ("Share of previous applications refused", "share"),
    "PREV_APPROVED_RATE": ("Share of previous applications approved", "share"),
    "PREV_GRANT_RATIO_MEAN": ("Share of previously requested amounts granted", "ratio"),
    "PREV_DAYS_DECISION_MAX": ("Time since the most recent previous application", "days_ago"),
    # Instalments
    "INS_COUNT": ("Past instalments", "count"),
    "INS_LATE_RATE": ("Share of past instalments paid late", "share"),
    "INS_LATE_RATE_12M": ("Share of instalments paid late in the last 12 months", "share"),
    "INS_LATE_COUNT": ("Instalments paid late", "count"),
    "INS_LATE_TREND": ("Recent lateness compared with the long-run pattern", "ratio"),
    "INS_UNDERPAID_RATE": ("Share of instalments paid below the amount due", "share"),
    "INS_DPD_MEAN": ("Average payment delay (days)", "number"),
    "INS_DPD_MAX": ("Longest payment delay (days)", "count"),
    "INS_DPD_MAX_12M": ("Longest payment delay in the last 12 months (days)", "count"),
    "INS_PAYMENT_RATIO_MEAN": ("Average share of each instalment paid", "ratio"),
    # Credit cards
    "CC_UTILISATION_MEAN": ("Average credit card utilisation", "share"),
    "CC_UTILISATION_MAX": ("Highest credit card utilisation", "share"),
    "CC_DRAWINGS_CNT_MEAN": ("Credit card drawings per month", "number"),
    "CC_MIN_ONLY_RATE": ("Share of months paying only the card minimum", "share"),
    "CC_ATM_SHARE_MEAN": ("Share of card drawings taken as cash", "share"),
    # Point-of-sale loans
    "POS_DPD_DEF_RATE": ("Share of months seriously late on point-of-sale loans", "share"),
    "POS_DPD_RATE": ("Share of months late on point-of-sale loans", "share"),
    "POS_COMPLETED_RATE": ("Share of point-of-sale loans completed", "share"),
}

_PREFIX_LABELS: Tuple[Tuple[str, str], ...] = (
    ("BURO_", "Other lenders"),
    ("BB_", "Other lenders, monthly"),
    ("PREV_", "Previous applications"),
    ("INS_", "Instalment history"),
    ("CC_", "Credit card history"),
    ("POS_", "Point-of-sale loans"),
    ("FLAG_DOCUMENT_", "Document provided"),
    ("AMT_REQ_CREDIT_BUREAU_", "Credit bureau enquiries"),
)


def feature_label(feature: str) -> str:
    """Plain-language label; a readable fallback for features without one."""
    if feature in _LABELS:
        return _LABELS[feature][0]
    for prefix, group in _PREFIX_LABELS:
        if feature.startswith(prefix):
            rest = feature[len(prefix) :].replace("_", " ").lower()
            return f"{group}: {rest}"
    return feature.replace("_", " ").capitalize()


def value_kind(feature: str) -> str:
    if feature in _LABELS:
        return _LABELS[feature][1]
    if feature.startswith("FLAG_"):
        return "flag"
    if feature.startswith("DAYS_"):
        return "days_ago"
    if feature.endswith(("_RATE", "_RATIO", "_SHARE_MEAN")):
        return "share"
    if feature.endswith(("_COUNT", "_CNT")):
        return "count"
    if feature.startswith("AMT_") or "_AMT_" in feature or feature.endswith(("_SUM", "_SUM_TOTAL")):
        return "amount"
    return "number"
