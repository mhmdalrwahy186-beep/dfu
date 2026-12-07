"""Train a challenger model from all saved backtest candidates (never auto-promoted).

    python -m scripts.train_model
"""
import json

from app.config import get_settings
from app.ml.registry import ModelRegistry

s = get_settings()
rows = []
for p in sorted((s.data_dir / "backtests").glob("BT-*.json")):
    rows += json.loads(p.read_text()).get("candidates", [])
meta = ModelRegistry(s.models_dir).train(rows)
print(json.dumps({k: meta[k] for k in ("version", "algorithm", "n_rows", "gates_passed", "gate_failures")}, indent=2))
print("Promote from the AI Model Performance page (admin) if gates passed.")
