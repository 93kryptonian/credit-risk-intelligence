"""Shared fixtures: a synthetic copy of the seven competition tables and one
end-to-end training run on it.

The synthetic data has the real column names and types, a learnable signal
and deliberate missing values, sentinels and point-in-time violations. It
contains no real records. It exercises code paths; its metrics mean nothing.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from creditrisk_ml.config import PipelineConfig

#: Rows deliberately placed after the application date (positive relative time).
INJECTED_DECISION_VIOLATIONS = 3


def write_synthetic_dataset(directory: Path, n: int = 1200, seed: int = 7) -> Path:
    """Write the seven CSVs the pipeline reads into ``directory``."""
    rng = np.random.default_rng(seed)
    directory.mkdir(parents=True, exist_ok=True)
    ids = np.arange(100001, 100001 + n)

    ext1 = np.where(rng.uniform(size=n) < 0.5, np.nan, rng.uniform(0.05, 0.95, n))
    ext2 = np.where(rng.uniform(size=n) < 0.01, np.nan, rng.uniform(0.05, 0.95, n))
    ext3 = np.where(rng.uniform(size=n) < 0.2, np.nan, rng.uniform(0.05, 0.95, n))
    days_birth = -rng.integers(7500, 25000, n)
    employed = -rng.integers(100, 12000, n)
    employed = np.where(rng.uniform(size=n) < 0.15, 365243, employed)
    income = rng.lognormal(11.8, 0.5, n).round(1)
    credit = (income * rng.uniform(1.0, 6.0, n)).round(1)
    annuity = np.where(rng.uniform(size=n) < 0.01, np.nan, (credit * rng.uniform(0.03, 0.09, n)).round(1))
    goods = np.where(rng.uniform(size=n) < 0.02, np.nan, (credit * rng.uniform(0.8, 1.0, n)).round(1))
    stacked = np.vstack([ext1, ext2, ext3])
    present = (~np.isnan(stacked)).sum(axis=0)
    ext_mean = np.where(present > 0, np.nansum(stacked, axis=0) / np.maximum(present, 1), 0.5)
    logit = -2.3 - 4.0 * (ext_mean - 0.5) + 0.00004 * (days_birth + 16000) + 0.6 * (annuity / income > 0.25)
    target = (rng.uniform(size=n) < 1 / (1 + np.exp(-np.nan_to_num(logit)))).astype(int)

    app = pd.DataFrame(
        {
            "SK_ID_CURR": ids,
            "TARGET": target,
            "NAME_CONTRACT_TYPE": rng.choice(["Cash loans", "Revolving loans"], n, p=[0.9, 0.1]),
            "CODE_GENDER": rng.choice(["F", "M"], n),
            "CNT_CHILDREN": rng.integers(0, 4, n),
            "AMT_INCOME_TOTAL": income,
            "AMT_CREDIT": credit,
            "AMT_ANNUITY": annuity,
            "AMT_GOODS_PRICE": goods,
            "CNT_FAM_MEMBERS": np.where(rng.uniform(size=n) < 0.01, np.nan, rng.integers(1, 6, n)),
            "DAYS_BIRTH": days_birth,
            "DAYS_EMPLOYED": employed,
            "DAYS_REGISTRATION": -rng.uniform(0, 15000, n).round(0),
            "DAYS_ID_PUBLISH": -rng.integers(0, 6000, n),
            "DAYS_LAST_PHONE_CHANGE": np.where(rng.uniform(size=n) < 0.01, np.nan, -rng.integers(0, 3000, n)),
            "EXT_SOURCE_1": ext1,
            "EXT_SOURCE_2": ext2,
            "EXT_SOURCE_3": ext3,
            "REGION_RATING_CLIENT": rng.integers(1, 4, n),
        }
    )
    for k in range(2, 6):
        app[f"FLAG_DOCUMENT_{k}"] = (rng.uniform(size=n) < [0.0, 0.0, 0.7, 0.05, 0.02, 0.01][k]).astype(int)
    for name, p in (
        ("FLAG_MOBIL", 0.999),
        ("FLAG_EMP_PHONE", 0.8),
        ("FLAG_WORK_PHONE", 0.2),
        ("FLAG_PHONE", 0.3),
        ("FLAG_EMAIL", 0.06),
        ("FLAG_CONT_MOBILE", 0.99),
    ):
        app[name] = (rng.uniform(size=n) < p).astype(int)
    for name in (
        "REG_REGION_NOT_LIVE_REGION",
        "REG_REGION_NOT_WORK_REGION",
        "LIVE_REGION_NOT_WORK_REGION",
        "REG_CITY_NOT_LIVE_CITY",
        "REG_CITY_NOT_WORK_CITY",
        "LIVE_CITY_NOT_WORK_CITY",
    ):
        app[name] = (rng.uniform(size=n) < 0.1).astype(int)
    app.to_csv(directory / "application_train.csv", index=False)

    risky = target.astype(bool)

    # bureau and bureau_balance (about 70% of applicants have external credit)
    rows, bb_rows, bureau_id = [], [], 5000000
    for i, cid in enumerate(ids):
        if rng.uniform() < 0.3:
            continue
        for _ in range(rng.integers(1, 5)):
            bureau_id += 1
            amount = float(rng.uniform(1e4, 5e5))
            overdue = float(rng.uniform(0, 5e3)) if rng.uniform() < (0.25 if risky[i] else 0.1) else 0.0
            rows.append(
                {
                    "SK_ID_CURR": cid,
                    "SK_ID_BUREAU": bureau_id,
                    "CREDIT_ACTIVE": rng.choice(["Active", "Closed"]),
                    "DAYS_CREDIT": -int(rng.integers(1, 2900)),
                    "CREDIT_DAY_OVERDUE": int(overdue > 0) * 30,
                    "DAYS_CREDIT_ENDDATE": int(rng.integers(-2000, 2000)),
                    "AMT_CREDIT_MAX_OVERDUE": overdue if overdue else np.nan,
                    "CNT_CREDIT_PROLONG": int(rng.integers(0, 2)),
                    "AMT_CREDIT_SUM": amount,
                    "AMT_CREDIT_SUM_DEBT": amount * float(rng.uniform(-0.05, 0.9)),
                    "AMT_CREDIT_SUM_LIMIT": float(rng.uniform(0, 1e4)),
                    "AMT_CREDIT_SUM_OVERDUE": overdue,
                    "AMT_ANNUITY": np.nan if rng.uniform() < 0.5 else amount * 0.05,
                }
            )
            for month in range(int(rng.integers(1, 8))):
                status = rng.choice(["C", "X", "0", "1", "2"], p=[0.3, 0.2, 0.4, 0.07, 0.03])
                bb_rows.append({"SK_ID_BUREAU": bureau_id, "MONTHS_BALANCE": -month, "STATUS": status})
    pd.DataFrame(rows).to_csv(directory / "bureau.csv", index=False)
    pd.DataFrame(bb_rows).to_csv(directory / "bureau_balance.csv", index=False)

    # previous applications, instalments, POS and credit card
    prev, ins, pos, card, prev_id = [], [], [], [], 2000000
    for i, cid in enumerate(ids):
        if rng.uniform() < 0.1:
            continue
        for _ in range(rng.integers(1, 4)):
            prev_id += 1
            applied = float(rng.uniform(1e4, 3e5))
            prev.append(
                {
                    "SK_ID_CURR": cid,
                    "SK_ID_PREV": prev_id,
                    "NAME_CONTRACT_STATUS": rng.choice(
                        ["Approved", "Refused", "Canceled"], p=[0.6, 0.3, 0.1]
                    ),
                    "AMT_ANNUITY": applied * 0.06,
                    "AMT_APPLICATION": applied,
                    "AMT_CREDIT": applied * float(rng.uniform(0.8, 1.1)),
                    "AMT_DOWN_PAYMENT": np.nan,
                    "RATE_DOWN_PAYMENT": np.nan if rng.uniform() < 0.5 else float(rng.uniform(0, 0.3)),
                    "DAYS_DECISION": -int(rng.integers(1, 2900)),
                    "CNT_PAYMENT": float(rng.integers(6, 36)),
                }
            )
            late_bias = 8 if (risky[i] and rng.uniform() < 0.3) else 0
            for k in range(int(rng.integers(2, 8))):
                due = -30 * (k + 1)
                ins.append(
                    {
                        "SK_ID_CURR": cid,
                        "SK_ID_PREV": prev_id,
                        "DAYS_INSTALMENT": float(due),
                        "DAYS_ENTRY_PAYMENT": float(min(due + rng.integers(-5, 6) + late_bias, 0)),
                        "AMT_INSTALMENT": 1000.0,
                        "AMT_PAYMENT": 1000.0 if rng.uniform() < 0.9 else 800.0,
                    }
                )
                pos.append(
                    {
                        "SK_ID_CURR": cid,
                        "MONTHS_BALANCE": -(k + 1),
                        "CNT_INSTALMENT": 12.0,
                        "CNT_INSTALMENT_FUTURE": float(max(12 - k, 0)),
                        "NAME_CONTRACT_STATUS": rng.choice(["Active", "Completed"], p=[0.8, 0.2]),
                        "SK_DPD": int(late_bias and rng.uniform() < 0.3) * 10,
                        "SK_DPD_DEF": 0,
                    }
                )
        if rng.uniform() < 0.3:
            limit = float(rng.uniform(2e4, 2e5))
            for month in range(int(rng.integers(1, 6))):
                balance = limit * float(rng.uniform(0, 1.0 if risky[i] else 0.8))
                card.append(
                    {
                        "SK_ID_CURR": cid,
                        "MONTHS_BALANCE": -(month + 1),
                        "AMT_BALANCE": balance,
                        "AMT_CREDIT_LIMIT_ACTUAL": limit,
                        "AMT_DRAWINGS_ATM_CURRENT": float(rng.uniform(0, 1e3)),
                        "AMT_DRAWINGS_CURRENT": float(rng.uniform(1e3, 5e3)),
                        "AMT_INST_MIN_REGULARITY": balance * 0.05,
                        "AMT_PAYMENT_CURRENT": balance * 0.06,
                        "AMT_TOTAL_RECEIVABLE": balance,
                        "CNT_DRAWINGS_CURRENT": float(rng.integers(0, 5)),
                        "SK_DPD": 0,
                        "SK_DPD_DEF": 0,
                    }
                )
    prev_frame = pd.DataFrame(prev)
    prev_frame.loc[prev_frame.index[:INJECTED_DECISION_VIOLATIONS], "DAYS_DECISION"] = 5
    prev_frame.to_csv(directory / "previous_application.csv", index=False)
    pd.DataFrame(ins).to_csv(directory / "installments_payments.csv", index=False)
    pd.DataFrame(pos).to_csv(directory / "POS_CASH_balance.csv", index=False)
    pd.DataFrame(card).to_csv(directory / "credit_card_balance.csv", index=False)
    return directory


@pytest.fixture(scope="session")
def synthetic_data_dir(tmp_path_factory) -> Path:
    return write_synthetic_dataset(tmp_path_factory.mktemp("synthetic") / "data")


@pytest.fixture(scope="session")
def trained_run(synthetic_data_dir, tmp_path_factory):
    """One full training run on the synthetic data: (config, results)."""
    from creditrisk_ml.training import run_training

    config = PipelineConfig(data_dir=synthetic_data_dir, output_dir=tmp_path_factory.mktemp("run"))
    return config, run_training(config)
