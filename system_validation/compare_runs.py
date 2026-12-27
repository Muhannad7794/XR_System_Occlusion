"""
compare_runs.py
===============
Step 5: collects the results of several runs into one table and one figure.

runs.csv holds one row per run. Analysing a run again replaces its row.

Usage
-----
    python3 system_validation/compare_runs.py              all runs
    python3 system_validation/compare_runs.py --runs a b   selected runs, in order
"""

import argparse
import os

import pandas as pd

import validation_common as vc
from validation_common import cc

METRICS = (
    ("delay_ms", "Delay (ms)", vc.LIMITS["delay_ms"]),
    ("trembling_px", "Trembling while still (px)", vc.LIMITS["trembling_px"]),
    ("visible_error_px", "Largest error, camera still (px)", vc.LIMITS["lens_error_px"]),
)


def optional(path):
    return cc.load_json(path) if os.path.isfile(path) else {}


def collect(run):
    p = vc.run_paths(run)
    settings = cc.load_json(p["settings"], "detect_markers.py")
    stillness, delay, lens = (optional(p[k]) for k in ("stillness", "delay", "lens"))
    lost = delay.get("lost_tracking", [])
    row = {"run": run}
    row.update({f"set_{k}": v for k, v in settings["runtime_settings"].items()})
    row.update({
        "delay_ms": delay.get("delay_ms"),
        "delay_uncertainty_ms": delay.get("delay_uncertainty_ms"),
        "pan_speed_median_deg_s": delay.get("pan_speed_median_deg_s"),
        "typical_error_px": delay.get("typical_error_while_panning_px"),
        "lost_tracking_count": len(lost) if delay else None,
        "lost_tracking_s": round(sum(e["duration_s"] for e in lost), 2) if delay else None,
        "trembling_px": stillness.get("trembling_px"),
        "wander_px": stillness.get("wander_px"),
        "visible_error_px": lens.get("largest_visible_error_px"),
        "drift_after_return_px": lens.get("drift_after_return_px"),
        "repeated_frames_percent": round(100 * settings["repeated_frames"] / settings["frames"], 1),
    })
    return row


def main():
    parser = argparse.ArgumentParser(description="Compare validation runs.")
    parser.add_argument("--runs", nargs="*", default=None)
    args = parser.parse_args()
    root = os.path.dirname(vc.run_paths("_")["runs"])
    available = sorted(
        d for d in (os.listdir(root) if os.path.isdir(root) else [])
        if os.path.isfile(os.path.join(root, d, "settings.json"))
    )
    runs = args.runs or available
    missing = [r for r in runs if r not in available]
    if missing or not runs:
        raise SystemExit(f"[ERROR] No results for: {', '.join(missing) or 'any run'}. "
                         f"Analysed runs: {', '.join(available) or 'none'}")

    pd.DataFrame([collect(r) for r in available]).to_csv(vc.run_paths("_")["runs"], index=False)
    table = pd.DataFrame([collect(r) for r in runs])
    print(table.dropna(axis=1, how="all").set_index("run").T.fillna("-").to_string())
    print(f"  table {os.path.relpath(vc.run_paths('_')['runs'], vc.BASE_DIR)}")

    shown = [m for m in METRICS if table[m[0]].notna().any()]
    if len(runs) < 2 or not shown:
        return
    fig, axes = vc.new_figure(rows=len(shown), height=(0.9 + 0.42 * len(runs)) * len(shown),
                              squeeze=False)
    for ax, (column, title, limit) in zip(axes[:, 0], shown):
        values = pd.to_numeric(table[column])
        ax.barh(range(len(runs)), values.fillna(0), height=0.5, color=vc.COLOURS["a"])
        vc.limit_line(ax, limit, f"Limit {limit:g}", horizontal=False)
        reach = max(values.max(), limit) * 1.18
        ax.set_xlim(min(0, values.min() * 1.3), reach)
        for i, value in enumerate(values):
            text = "not measured" if pd.isna(value) else f"{value:.3g}"
            ax.text(max(0 if pd.isna(value) else value, 0) + reach * 0.01, i, text,
                    va="center", color=vc.INK, fontsize=10, zorder=4,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})
        ax.set_yticks(range(len(runs)), runs)
        ax.invert_yaxis()
        ax.grid(axis="y", visible=False)
        ax.set_title(title)
        ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), borderaxespad=0.2)
    vc.save_figure(fig, vc.run_paths("_")["compare_plots"], "comparison.png")


if __name__ == "__main__":
    main()
