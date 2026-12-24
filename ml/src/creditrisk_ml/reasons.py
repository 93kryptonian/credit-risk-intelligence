"""Reason-code eligibility and the reason-code catalog.

Three properties of a feature are kept separate (decision D3):

* **model input**: whether the model uses the feature. Decided at training
  time; nothing here changes it.
* **explanation visibility**: every feature's contribution is shown in the
  complete explanation. Nothing here hides one.
* **reason-code eligibility**: whether the feature may be offered to the
  analyst as a reason. Decided here, by an explicit class per feature.

Classes:

``eligible``
    May produce a reason code.
``barred_protected``
    Never produces a reason code: age and anything computed from it.
``barred_pending``
    Not classified yet, or classification in doubt. Never produces a reason
    code until classified. **Any feature without an entry is barred_pending**,
    so a new feature fails closed.

Reason codes are deterministic: they depend only on one record's scorecard
contributions, the catalog and the classification. No language model is
involved.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence, Tuple

ELIGIBILITY_VERSION = "1.0.0"
CATALOG_VERSION = "1.0.0"
DEFAULT_REASON_LIMIT = 4

ELIGIBLE = "eligible"
BARRED_PROTECTED = "barred_protected"
BARRED_PENDING = "barred_pending"
CLASSES = (ELIGIBLE, BARRED_PROTECTED, BARRED_PENDING)

#: Explicit classification. Owner decisions of 2026-12-11 and 2026-12-21:
#: age and age-derived features are barred; region ratings and household
#: counts (and ratios built from them) are barred-pending.
_EXPLICIT: Dict[str, str] = {
    # Age, under every name, and features computed from it.
    "AGE_YEARS": BARRED_PROTECTED,
    "DAYS_BIRTH": BARRED_PROTECTED,
    "EMPLOYED_RATIO": BARRED_PROTECTED,  # DAYS_EMPLOYED / DAYS_BIRTH
    "AGE_AT_FIRST_JOB": BARRED_PROTECTED,  # AGE_YEARS - EMPLOYED_YEARS
    # Gender is not a model input; listed so it can never become a reason.
    "CODE_GENDER": BARRED_PROTECTED,
    # Location rating: may act as a location proxy.
    "REGION_RATING_CLIENT": BARRED_PENDING,
    "REGION_RATING_CLIENT_W_CITY": BARRED_PENDING,
    # Household composition and ratios derived from it.
    "CNT_CHILDREN": BARRED_PENDING,
    "CNT_FAM_MEMBERS": BARRED_PENDING,
    "CHILDREN_RATIO": BARRED_PENDING,
    "INCOME_PER_CAPITA": BARRED_PENDING,
    "INCOME_PER_ADULT": BARRED_PENDING,
    # Flags the "not employed" sentinel, which mostly marks pensioners: a
    # strong age proxy, so held until classified.
    "DAYS_EMPLOYED_ANOM": BARRED_PENDING,
    # Loan structure and affordability.
    "AMT_CREDIT": ELIGIBLE,
    "AMT_ANNUITY": ELIGIBLE,
    "AMT_GOODS_PRICE": ELIGIBLE,
    "AMT_INCOME_TOTAL": ELIGIBLE,
    "DTI": ELIGIBLE,
    "LTI": ELIGIBLE,
    "CREDIT_TERM": ELIGIBLE,
    "GOODS_CREDIT_RATIO": ELIGIBLE,
    "TOTAL_DEBT_SERVICE_RATIO": ELIGIBLE,
    # Employment tenure (correlates with age but is not age; owner note).
    "DAYS_EMPLOYED": ELIGIBLE,
    "EMPLOYED_YEARS": ELIGIBLE,
    # External credit scores and the summaries built from them.
    "EXT_SOURCE_MEAN": ELIGIBLE,
    "EXT_SOURCE_MIN": ELIGIBLE,
    "EXT_SOURCE_MAX": ELIGIBLE,
    "EXT_SOURCE_STD": ELIGIBLE,
    "EXT_SOURCE_COUNT": ELIGIBLE,
    # Availability of credit history.
    "HAS_BUREAU": ELIGIBLE,
    "HAS_BUREAU_BALANCE": ELIGIBLE,
    "HAS_PREV_APP": ELIGIBLE,
    "HAS_INSTALMENTS": ELIGIBLE,
    "HAS_CREDIT_CARD": ELIGIBLE,
    "HAS_POS_CASH": ELIGIBLE,
    "HISTORY_SOURCE_COUNT": ELIGIBLE,
    "IS_THIN_FILE": ELIGIBLE,
}

#: Prefixes classified as a group: external scores and credit-history
#: aggregates (bureau, bureau balance, previous applications, instalments,
#: credit cards, point-of-sale loans).
_ELIGIBLE_PREFIXES: Tuple[str, ...] = ("EXT_SOURCE_", "BURO_", "BB_", "PREV_", "INS_", "CC_", "POS_")


def eligibility_class(feature: str) -> str:
    """The reason-code class of a feature. Unlisted features are barred_pending."""
    explicit = _EXPLICIT.get(feature)
    if explicit is not None:
        return explicit
    if feature.startswith(_ELIGIBLE_PREFIXES):
        return ELIGIBLE
    return BARRED_PENDING


def is_reason_eligible(feature: str) -> bool:
    return eligibility_class(feature) == ELIGIBLE


@dataclass(frozen=True)
class CatalogEntry:
    """One reason code: stable code, fixed neutral text, the features it covers."""

    code: str
    text: str
    features: Tuple[str, ...]


#: Ordered catalog. Order is the tie-break when two codes have the same
#: contribution. Text is neutral and describes the model's input, not a cause.
REASON_CATALOG: Tuple[CatalogEntry, ...] = (
    CatalogEntry(
        "R01",
        "External credit scores are in a higher-risk range.",
        (
            "EXT_SOURCE_MEAN",
            "EXT_SOURCE_MIN",
            "EXT_SOURCE_MAX",
            "EXT_SOURCE_1",
            "EXT_SOURCE_2",
            "EXT_SOURCE_3",
        ),
    ),
    CatalogEntry(
        "R02",
        "Recent or frequent late payments on previous instalments.",
        ("INS_LATE_RATE", "INS_LATE_RATE_12M", "INS_DPD_MAX_12M", "INS_DPD_MEAN"),
    ),
    CatalogEntry("R03", "Previous instalments paid below the amount due.", ("INS_UNDERPAID_RATE",)),
    CatalogEntry(
        "R04",
        "Outcomes of previous credit applications with this lender.",
        ("PREV_REFUSED_RATE", "PREV_REFUSED_COUNT", "PREV_APPROVED_RATE", "PREV_GRANT_RATIO_MEAN"),
    ),
    CatalogEntry("R05", "High use of credit limits at other lenders.", ("BURO_UTILISATION",)),
    CatalogEntry(
        "R06",
        "Number or share of open credits at other lenders.",
        ("BURO_ACTIVE_COUNT", "BURO_ACTIVE_RATIO"),
    ),
    CatalogEntry(
        "R07",
        "Timing of credit opened with other lenders.",
        ("BURO_DAYS_CREDIT_MEAN", "BURO_DAYS_CREDIT_MAX", "BURO_DAYS_CREDIT_MIN"),
    ),
    CatalogEntry("R08", "High credit card utilisation.", ("CC_UTILISATION_MEAN",)),
    CatalogEntry("R09", "Frequent cash drawings on credit cards.", ("CC_DRAWINGS_CNT_MEAN",)),
    CatalogEntry("R10", "Length of current employment.", ("DAYS_EMPLOYED", "EMPLOYED_YEARS")),
    CatalogEntry("R11", "Loan amount relative to the price of the goods financed.", ("GOODS_CREDIT_RATIO",)),
)


def _feature_to_code() -> Dict[str, CatalogEntry]:
    mapping: Dict[str, CatalogEntry] = {}
    for entry in REASON_CATALOG:
        for feature in entry.features:
            if feature in mapping:
                raise ValueError(f"{feature} mapped to two reason codes")
            if not is_reason_eligible(feature):
                raise ValueError(f"catalog maps a barred feature: {feature}")
            mapping[feature] = entry
    return mapping


FEATURE_TO_CODE: Mapping[str, CatalogEntry] = _feature_to_code()


@dataclass(frozen=True)
class ReasonSource:
    feature: str
    amount: float


@dataclass(frozen=True)
class ReasonCode:
    code: str
    text: str
    amount: float  # combined contribution, in the explanation's unit (negative = raises risk)
    sources: Tuple[ReasonSource, ...]


def select_reason_codes(
    contributions: Sequence[object], limit: int = DEFAULT_REASON_LIMIT
) -> List[ReasonCode]:
    """Reason codes for one record from its scorecard contributions.

    ``contributions`` are :class:`creditrisk_ml.explain.Contribution` objects
    from a scorecard explanation (amount in points against the applicant's
    median factor; negative raises risk).

    1. keep reason-eligible contributions; barred features are skipped here
       (and only here: they stay in the explanation);
    2. map each feature to its catalog code; features without a code are skipped;
    3. combine the contributions of each code into a net amount, so features
       describing the same thing (for example days and years employed) are
       judged together and a code appears once;
    4. keep codes whose net amount raises risk (negative);
    5. rank by net shortfall, largest first; ties by catalog order;
    6. return at most ``limit``.
    """
    if limit < 0:
        raise ValueError("limit must be >= 0")
    order = {entry.code: position for position, entry in enumerate(REASON_CATALOG)}
    grouped: Dict[str, List[ReasonSource]] = {}
    for c in contributions:
        feature = getattr(c, "feature")
        if not is_reason_eligible(feature):
            continue
        entry = FEATURE_TO_CODE.get(feature)
        if entry is None:
            continue
        grouped.setdefault(entry.code, []).append(ReasonSource(feature, float(getattr(c, "amount"))))
    by_code = {entry.code: entry for entry in REASON_CATALOG}
    codes = []
    for code, sources in grouped.items():
        net = float(sum(s.amount for s in sources))
        if net >= 0:
            continue
        codes.append(
            ReasonCode(
                code=code,
                text=by_code[code].text,
                amount=net,
                sources=tuple(sorted(sources, key=lambda s: (s.amount, s.feature))),
            )
        )
    codes.sort(key=lambda r: (r.amount, order[r.code]))
    return codes[:limit]
