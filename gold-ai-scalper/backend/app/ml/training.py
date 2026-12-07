"""Model training with purged walk-forward validation, calibration and
champion/challenger promotion gates.

Target: did the rule-based setup end with a positive net R (after costs)?
Dataset: backtest candidates (and, as they accumulate, closed live/paper
signals). Rows are ordered by time; folds are contiguous blocks with an
embargo gap so that overlapping trades never straddle train/test.
"""
from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.features import FEATURES

log = logging.getLogger("gold.ml")


def model_factories() -> dict:
    f = {
        "logistic_regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=2000)),
        "random_forest": lambda: RandomForestClassifier(n_estimators=300, max_depth=5, min_samples_leaf=20,
                                                        n_jobs=-1, random_state=7),
        "gradient_boosting": lambda: GradientBoostingClassifier(n_estimators=150, max_depth=2, learning_rate=0.05,
                                                                subsample=0.8, random_state=7),
    }
    try:
        from xgboost import XGBClassifier

        f["xgboost"] = lambda: XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8,
                                             colsample_bytree=0.8, min_child_weight=10, reg_lambda=2.0,
                                             eval_metric="logloss", random_state=7, n_jobs=2, verbosity=0)
    except ImportError:  # pragma: no cover
        pass
    try:
        from lightgbm import LGBMClassifier

        f["lightgbm"] = lambda: LGBMClassifier(n_estimators=200, num_leaves=8, learning_rate=0.05,
                                               min_child_samples=25, subsample=0.8, subsample_freq=1,
                                               colsample_bytree=0.8, reg_lambda=2.0, random_state=7, verbose=-1)
    except ImportError:  # pragma: no cover
        pass
    return f


def build_dataset(rows: list[dict]) -> pd.DataFrame:
    """rows: signal dicts with 'features', 'realized_r', 'created_at', 'fill_price'."""
    recs = []
    for r in rows:
        if r.get("fill_price") is None or "features" not in r or r.get("closed_at") is None:
            continue
        rec = {k: float(r["features"].get(k, 0.0)) for k in FEATURES}
        rec["t"] = pd.Timestamp(r["created_at"])
        rec["t_close"] = pd.Timestamp(r["closed_at"])
        rec["r"] = float(r["realized_r"])
        rec["y"] = int(r["realized_r"] > 0.05)
        rec["rule_score"] = float(r.get("rule_score", r.get("score", 0)))
        recs.append(rec)
    df = pd.DataFrame(recs)
    return df.sort_values("t").reset_index(drop=True) if not df.empty else df


def purged_splits(df: pd.DataFrame, n_splits: int = 5, min_train: int = 100) -> list[tuple[np.ndarray, np.ndarray]]:
    """Expanding-window splits; training rows whose trade closed after the test
    block starts are purged (embargo against overlapping outcomes)."""
    n = len(df)
    edges = np.linspace(0, n, n_splits + 2).astype(int)
    out = []
    for k in range(1, n_splits + 1):
        test_idx = np.arange(edges[k], edges[k + 1])
        if len(test_idx) == 0:
            continue
        test_start = df["t"].iloc[test_idx[0]]
        train_idx = np.arange(0, edges[k])
        train_idx = train_idx[(df["t_close"].iloc[train_idx] < test_start).to_numpy()]
        if len(train_idx) >= min_train:
            out.append((train_idx, test_idx))
    return out


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    tot = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        m = (p >= a) & (p < b if b < 1 else p <= b)
        if m.any():
            tot += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(tot)


def fit_calibrated(factory, X: np.ndarray, y: np.ndarray, method: str = "sigmoid"):
    """Fit on the first 80% (time-ordered), calibrate on the last 20%."""
    cut = int(len(X) * 0.8)
    base = factory()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        base.fit(X[:cut], y[:cut])
        if len(np.unique(y[cut:])) < 2:
            return base
        try:
            from sklearn.frozen import FrozenEstimator  # sklearn >= 1.6

            cal = CalibratedClassifierCV(FrozenEstimator(base), method=method)
        except ImportError:  # pragma: no cover
            cal = CalibratedClassifierCV(base, method=method, cv="prefit")
        cal.fit(X[cut:], y[cut:])
    return cal


@dataclass
class EvalResult:
    name: str
    folds: list[dict]
    summary: dict


def evaluate_models(df: pd.DataFrame, n_splits: int = 5, threshold: float = 0.55, rule_threshold: float = 85.0,
                    models: list[str] | None = None) -> dict[str, EvalResult]:
    X, y, r = df[FEATURES].to_numpy(), df["y"].to_numpy(), df["r"].to_numpy()
    splits = purged_splits(df, n_splits)
    if not splits:
        raise ValueError(f"not enough data for walk-forward validation ({len(df)} rows)")
    facs = model_factories()
    results: dict[str, EvalResult] = {}
    # rule-based baseline on the same OOS blocks
    base_folds = []
    for tr, te in splits:
        sel = df["rule_score"].to_numpy()[te] >= rule_threshold
        base_rate = float(y[tr].mean())
        base_folds.append({"n_test": len(te), "brier_base_rate": float(brier_score_loss(y[te], np.full(len(te), base_rate))),
                           "rule_trades": int(sel.sum()),
                           "rule_expectancy_r": float(r[te][sel].mean()) if sel.any() else None,
                           "all_expectancy_r": float(r[te].mean())})
    results["rule_baseline"] = EvalResult("rule_baseline", base_folds, _summ(base_folds))
    for name, fac in facs.items():
        if models and name not in models:
            continue
        folds = []
        for (tr, te), bf in zip(splits, base_folds):
            if len(np.unique(y[tr])) < 2:
                continue
            m = fit_calibrated(fac, X[tr], y[tr])
            p = m.predict_proba(X[te])[:, 1]
            sel = p >= threshold
            fold = {"n_train": len(tr), "n_test": len(te),
                    "auc": float(roc_auc_score(y[te], p)) if len(np.unique(y[te])) > 1 else None,
                    "brier": float(brier_score_loss(y[te], p)), "log_loss": float(log_loss(y[te], p, labels=[0, 1])),
                    "ece": ece(y[te], p), "brier_base_rate": bf["brier_base_rate"],
                    "model_trades": int(sel.sum()),
                    "model_expectancy_r": float(r[te][sel].mean()) if sel.any() else None,
                    "rule_expectancy_r": bf["rule_expectancy_r"], "all_expectancy_r": bf["all_expectancy_r"]}
            folds.append(fold)
        results[name] = EvalResult(name, folds, _summ(folds))
    return results


def _summ(folds: list[dict]) -> dict:
    out = {}
    if not folds:
        return out
    for k in folds[0]:
        vals = [f[k] for f in folds if f.get(k) is not None]
        if vals and isinstance(vals[0], (int, float)):
            out[k] = round(float(np.mean(vals)), 5)
    out["folds"] = len(folds)
    return out


@dataclass
class PromotionGates:
    min_rows: int = 300
    min_folds: int = 3
    min_brier_improvement: float = 0.002  # vs base-rate predictor
    max_ece: float = 0.08
    min_expectancy_gain_r: float = 0.03  # filtered trades vs rule-based baseline
    min_trades_per_fold: float = 10


def check_gates(res: EvalResult, baseline: EvalResult, n_rows: int, g: PromotionGates = PromotionGates()) -> tuple[bool, list[str]]:
    s, b = res.summary, baseline.summary
    fails = []
    if n_rows < g.min_rows:
        fails.append(f"rows {n_rows} < {g.min_rows}")
    if s.get("folds", 0) < g.min_folds:
        fails.append(f"folds {s.get('folds', 0)} < {g.min_folds}")
    if "brier" in s and s["brier_base_rate"] - s["brier"] < g.min_brier_improvement:
        fails.append(f"Brier improvement {s['brier_base_rate'] - s['brier']:.4f} < {g.min_brier_improvement}")
    if s.get("ece", 1) > g.max_ece:
        fails.append(f"calibration error {s.get('ece', 1):.3f} > {g.max_ece}")
    me, re_ = s.get("model_expectancy_r"), b.get("rule_expectancy_r")
    if me is None:
        fails.append("model selected no trades out-of-sample")
    elif re_ is not None and me - re_ < g.min_expectancy_gain_r:
        fails.append(f"OOS expectancy gain {me - re_:+.3f}R < {g.min_expectancy_gain_r}R over rule baseline")
    if s.get("model_trades", 0) < g.min_trades_per_fold:
        fails.append(f"avg OOS trades per fold {s.get('model_trades', 0):.1f} < {g.min_trades_per_fold}")
    return not fails, fails


def feature_importance(model, names: list[str]) -> list[dict]:
    est = model
    if hasattr(est, "calibrated_classifiers_"):
        est = est.calibrated_classifiers_[0].estimator
        est = getattr(est, "estimator", est)  # FrozenEstimator
    if hasattr(est, "steps"):
        est = est.steps[-1][1]
    if hasattr(est, "feature_importances_"):
        vals = np.asarray(est.feature_importances_, dtype=float)
    elif hasattr(est, "coef_"):
        vals = np.abs(np.asarray(est.coef_, dtype=float)).ravel()
    else:
        return []
    tot = vals.sum() or 1.0
    return sorted([{"feature": n, "importance": round(float(v / tot), 4)} for n, v in zip(names, vals)],
                  key=lambda x: -x["importance"])
