"""Model registry: versioning, champion/challenger, controlled promotion, rollback, drift.

Models are stored under ``data/models/<version>/`` (joblib + metadata.json).
A newly trained model is always a *challenger*. It becomes *champion* only via
``promote`` (admin action, audited) and only if its validation passed the
gates — retrained models are never auto-deployed. Even a champion is only used
by the signal engine when ``ml.use_model`` is switched on.
"""
from __future__ import annotations

import json
import secrets
import shutil
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from app.core.timeutils import iso, utcnow
from app.ml.features import FEATURES
from app.ml.training import (PromotionGates, build_dataset, check_gates, evaluate_models, feature_importance,
                             fit_calibrated, model_factories)


class ModelRegistry:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._loaded: tuple[str, object] | None = None

    # ------------------------------------------------------------ storage
    def _meta_path(self, v: str) -> Path:
        return self.root / v / "metadata.json"

    def list(self) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir(), reverse=True):
            mp = d / "metadata.json"
            if mp.exists():
                out.append(json.loads(mp.read_text()))
        return out

    def get(self, version: str) -> dict | None:
        mp = self._meta_path(version)
        return json.loads(mp.read_text()) if mp.exists() else None

    def _save_meta(self, meta: dict) -> None:
        self._meta_path(meta["version"]).write_text(json.dumps(meta, indent=2, default=str))

    def champion(self) -> dict | None:
        return next((m for m in self.list() if m.get("status") == "champion"), None)

    # ----------------------------------------------------------- training
    def train(self, rows: list[dict], n_splits: int = 5, threshold: float = 0.55, rule_threshold: float = 85.0,
              gates: PromotionGates = PromotionGates(), models: list[str] | None = None) -> dict:
        df = build_dataset(rows)
        if len(df) < 60:
            raise ValueError(f"only {len(df)} labelled rows; need more history (backtest candidates or closed signals)")
        results = evaluate_models(df, n_splits, threshold, rule_threshold, models)
        baseline = results.pop("rule_baseline")
        ranked = sorted(results.values(), key=lambda r: r.summary.get("log_loss", 9e9))
        if not ranked:
            raise ValueError("no model could be evaluated")
        best = ranked[0]
        passed, fails = check_gates(best, baseline, len(df), gates)
        fac = model_factories()[best.name]
        model = fit_calibrated(fac, df[FEATURES].to_numpy(), df["y"].to_numpy())
        version = f"m{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2)}"
        d = self.root / version
        d.mkdir(parents=True)
        joblib.dump(model, d / "model.joblib")
        ref = df[FEATURES].quantile(np.linspace(0, 1, 11)).to_dict()
        meta = {
            "version": version, "created_at": iso(utcnow()), "status": "challenger", "algorithm": best.name,
            "features": FEATURES, "n_rows": len(df), "positive_rate": round(float(df["y"].mean()), 4),
            "data_start": df["t"].iloc[0].isoformat(), "data_end": df["t"].iloc[-1].isoformat(),
            "threshold": threshold, "validation": {k: {"summary": v.summary, "folds": v.folds} for k, v in results.items()},
            "baseline": {"summary": baseline.summary, "folds": baseline.folds},
            "gates_passed": passed, "gate_failures": fails,
            "feature_importance": feature_importance(model, FEATURES),
            "reference_quantiles": {k: {str(q): float(v) for q, v in qs.items()} for k, qs in ref.items()},
        }
        self._save_meta(meta)
        return meta

    # ---------------------------------------------------------- lifecycle
    def promote(self, version: str, force: bool = False) -> dict:
        meta = self.get(version)
        if meta is None:
            raise KeyError(version)
        if not meta.get("gates_passed") and not force:
            raise PermissionError("model did not pass validation gates: " + "; ".join(meta.get("gate_failures", [])))
        for m in self.list():
            if m.get("status") == "champion" and m["version"] != version:
                m["status"] = "retired"
                m["retired_at"] = iso(utcnow())
                self._save_meta(m)
        meta["status"] = "champion"
        meta["promoted_at"] = iso(utcnow())
        self._save_meta(meta)
        self._loaded = None
        return meta

    def rollback(self) -> dict | None:
        """Restore the most recently retired model as champion."""
        current = self.champion()
        retired = [m for m in self.list() if m.get("status") == "retired"]
        if not retired:
            return None
        prev = max(retired, key=lambda m: m.get("retired_at", ""))
        if current:
            current["status"] = "rolled_back"
            self._save_meta(current)
        prev["status"] = "champion"
        prev["promoted_at"] = iso(utcnow())
        self._save_meta(prev)
        self._loaded = None
        return prev

    def delete(self, version: str) -> None:
        meta = self.get(version)
        if meta and meta.get("status") == "champion":
            raise PermissionError("cannot delete the champion")
        shutil.rmtree(self.root / version, ignore_errors=True)

    # ---------------------------------------------------------- inference
    def predictor(self):
        champ = self.champion()
        if champ is None:
            return None
        if self._loaded is None or self._loaded[0] != champ["version"]:
            self._loaded = (champ["version"], joblib.load(self.root / champ["version"] / "model.joblib"))
        model = self._loaded[1]

        def predict(features: dict) -> float | None:
            x = np.array([[features.get(k, 0.0) for k in champ["features"]]])
            return float(model.predict_proba(x)[0, 1])

        return predict

    def drift(self, recent_features: list[dict], psi_alert: float = 0.25) -> dict:
        """Population Stability Index of recent features vs the champion's training reference."""
        champ = self.champion()
        if champ is None or len(recent_features) < 30:
            return {"status": "insufficient data", "n": len(recent_features)}
        df = pd.DataFrame(recent_features)
        out = {}
        for f, qs in champ["reference_quantiles"].items():
            if f not in df:
                continue
            edges = np.unique(np.array(list(qs.values()), dtype=float))
            if len(edges) < 3:
                continue
            ref = np.full(len(edges) - 1, 1.0 / (len(edges) - 1))
            cur, _ = np.histogram(np.clip(df[f].to_numpy(), edges[0], edges[-1]), bins=edges)
            cur = cur / max(1, cur.sum())
            cur = np.clip(cur, 1e-4, None)
            out[f] = round(float(np.sum((cur - ref) * np.log(cur / ref))), 4)
        worst = sorted(out.items(), key=lambda kv: -kv[1])[:8]
        return {"status": "drift" if any(v > psi_alert for v in out.values()) else "ok", "psi": dict(worst),
                "n": len(recent_features), "alert_threshold": psi_alert}
