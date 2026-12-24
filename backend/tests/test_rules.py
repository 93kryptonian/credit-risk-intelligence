"""Risk rules: pure function, hand-written PDs, no database or models."""

import pytest
from pydantic import ValidationError

from app.rules import (
    DEFAULT_RULE_SET,
    RuleInputs,
    RuleSetDocument,
    apply_rules,
    document_sha256,
    is_override,
)

DOC = RuleSetDocument.model_validate(DEFAULT_RULE_SET)


def inputs(pd_value, challenger=None, completeness=1.0, sources=3, at=1_700_000_000.0):
    return RuleInputs(pd_value, challenger, completeness, sources, at)


@pytest.mark.parametrize(
    "pd_value,band",
    [
        (0.0001, "A"),
        (0.03, "A"),
        (0.0301, "B"),
        (0.06, "B"),
        (0.0601, "C"),
        (0.10, "C"),
        (0.18, "D"),
        (0.1801, "E"),
        (0.9999, "E"),
    ],
)
def test_band_boundaries(pd_value, band):
    assert apply_rules(DOC, inputs(pd_value)).risk_band == band


@pytest.mark.parametrize(
    "pd_value,suggestion",
    [
        (0.02, "APPROVE"),
        (0.06, "APPROVE"),
        (0.0601, "REFER"),
        (0.17, "REFER"),
        (0.18, "DECLINE"),
        (0.5, "DECLINE"),
    ],
)
def test_suggestion(pd_value, suggestion):
    assert apply_rules(DOC, inputs(pd_value)).system_suggestion == suggestion


def test_flag_turns_approve_into_refer_but_never_creates_decline():
    thin = apply_rules(DOC, inputs(0.02, sources=0))
    assert thin.review_flags == ["THIN_FILE"] and thin.system_suggestion == "REFER"
    low = apply_rules(DOC, inputs(0.02, completeness=0.5))
    assert low.review_flags == ["LOW_COMPLETENESS"] and low.system_suggestion == "REFER"
    # A flag on a low-risk case never produces a decline.
    assert all(
        apply_rules(DOC, inputs(p, sources=0, completeness=0.1)).system_suggestion != "DECLINE"
        for p in (0.01, 0.05, 0.1)
    )


def test_challenger_only_raises_models_differ():
    far = apply_rules(DOC, inputs(0.02, challenger=0.30))  # A vs E
    assert far.review_flags == ["MODELS_DIFFER"] and far.system_suggestion == "REFER"
    near = apply_rules(DOC, inputs(0.02, challenger=0.04))  # A vs B
    assert near.review_flags == [] and near.system_suggestion == "APPROVE"
    # A challenger saying "high risk" cannot make a decline on its own.
    assert far.system_suggestion != "DECLINE"
    # Band and suggestion come from the champion alone.
    assert (
        apply_rules(DOC, inputs(0.02, challenger=0.30)).risk_band == apply_rules(DOC, inputs(0.02)).risk_band
    )


def test_priority_flagged_first_then_higher_pd_then_older():
    keys = {
        "flagged_low_pd": apply_rules(DOC, inputs(0.02, sources=0)).priority_key,
        "clean_high_pd": apply_rules(DOC, inputs(0.40)).priority_key,
        "clean_low_pd": apply_rules(DOC, inputs(0.05)).priority_key,
        "clean_low_pd_older": apply_rules(DOC, inputs(0.05, at=1_600_000_000.0)).priority_key,
    }
    order = sorted(keys, key=keys.get)
    assert order == ["flagged_low_pd", "clean_high_pd", "clean_low_pd_older", "clean_low_pd"]


def test_deterministic_and_trace_complete():
    a, b = apply_rules(DOC, inputs(0.07, 0.2, 0.6, 0)), apply_rules(DOC, inputs(0.07, 0.2, 0.6, 0))
    assert a == b
    assert {t["flag"] for t in a.trace["flags"]} == {"MODELS_DIFFER", "THIN_FILE", "LOW_COMPLETENESS"}
    assert a.trace["suggestion"]["value"] == a.system_suggestion


@pytest.mark.parametrize(
    "suggestion,recommendation,expected",
    [
        ("APPROVE", "DECLINE", True),
        ("DECLINE", "APPROVE", True),
        ("APPROVE", "APPROVE", False),
        ("DECLINE", "DECLINE", False),
        ("REFER", "APPROVE", False),
        ("REFER", "DECLINE", False),
        ("APPROVE", "REQUEST_INFORMATION", False),
        ("DECLINE", "REQUEST_INFORMATION", False),
    ],
)
def test_override_matrix(suggestion, recommendation, expected):
    assert is_override(suggestion, recommendation) is expected


def test_rule_set_validation():
    def bad(**change):
        document = {**DEFAULT_RULE_SET, **change}
        with pytest.raises(ValidationError):
            RuleSetDocument.model_validate(document)

    bad(risk_bands=DEFAULT_RULE_SET["risk_bands"][:1])
    bad(
        risk_bands=[{"band": "A", "label": "x", "pd_max": 0.1}, {"band": "B", "label": "y", "pd_max": 0.5}]
    )  # does not end at 1
    bad(
        risk_bands=[
            {"band": "A", "label": "x", "pd_max": 0.5},
            {"band": "B", "label": "y", "pd_max": 0.2},
            {"band": "C", "label": "z", "pd_max": 1.0},
        ]
    )
    bad(suggestion={"approve_pd_max": 0.3, "decline_pd_min": 0.2})


def test_document_hash_is_stable():
    assert document_sha256(DOC.model_dump(mode="json")) == document_sha256(DOC.model_dump(mode="json"))
