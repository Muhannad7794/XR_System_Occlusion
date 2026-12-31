"""
analyse_lens.py
===============
Step 4: how the error changes across the image, measured only in still
periods, where delay and smoothing cannot cause an error.

Two errors are given per still period, both relative to the first one:
    visible      marker against the real, distorted image: what the viewer sees.
    undistorted  the same after removing the lens distortion of the
                 calibration. This is what would remain with a perfect
                 distortion correction (tracking drift, placement, calibration).

When the marker returns to where it started, the change is reported as drift:
the lens cannot cause it, because the image position is the same.
"""

import argparse
import os

import numpy as np

import validation_common as vc
from validation_common import cc

RETURN_DISTANCE_PX = 100.0
MIN_SPREAD_PX = 200.0


def main():
    parser = argparse.ArgumentParser(
        description="Error across the image in still periods."
    )
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    p = vc.run_paths(args.run)
    frames, settings = vc.load_frames(args.run)
    fps = settings["fps"]
    K = np.asarray(settings["plate_camera_matrix"])
    good = vc.usable(frames)
    # Lost tracking is reported by the delay step and is not a lens error.
    if os.path.isfile(p["delay"]):
        t = frames["time_s"].to_numpy()
        for event in cc.load_json(p["delay"])["lost_tracking"]:
            end = event["start_s"] + event["duration_s"] + vc.HOLD_MARGIN_S
            good &= ~((t >= event["start_s"]) & (t <= end))

    holds = []
    for start_s, end_s in settings["holds_s"]:
        part = frames.iloc[int(start_s * fps) : int(end_s * fps)]
        part = part[good[part.index]]
        if len(part) < 0.5 * vc.MIN_HOLD_S * fps:
            continue
        middle = part.median(numeric_only=True)
        holds.append(
            {
                "start_s": start_s,
                "end_s": end_s,
                "marker_x": middle["marker_x"],
                "from_centre_px": middle["marker_x"] - K[0, 2],
                "visible": np.array(
                    [
                        middle["marker_x"] - middle["seen_x"],
                        middle["marker_y"] - middle["seen_y"],
                    ]
                ),
                "undistorted": np.array(
                    [
                        middle["marker_x"] - middle["target_x"],
                        middle["marker_y"] - middle["target_y"],
                    ]
                ),
            }
        )
    if len(holds) < 2:
        print("  only one still period in this run: lens error not evaluated")
        return

    reference = holds[0]
    origin = {name: reference[name].copy() for name in ("visible", "undistorted")}
    rows = []
    for hold in holds:
        row = {
            "start_s": hold["start_s"],
            "end_s": hold["end_s"],
            "marker_from_centre_px": round(float(hold["from_centre_px"]), 1),
        }
        for name in ("visible", "undistorted"):
            change = hold[name] - origin[name]
            row[f"{name}_error_x_px"] = round(float(change[0]), 2)
            row[f"{name}_error_y_px"] = round(float(change[1]), 2)
            row[f"{name}_error_px"] = round(float(np.hypot(*change)), 2)
        rows.append(row)

    positions = [r["marker_from_centre_px"] for r in rows]
    spread = max(positions) - min(positions)
    returns = [
        r
        for r in rows[1:]
        if abs(r["marker_from_centre_px"] - rows[0]["marker_from_centre_px"])
        < RETURN_DISTANCE_PX
    ]
    enough = spread >= MIN_SPREAD_PX
    worst = max(rows, key=lambda r: r["visible_error_px"])
    limit = vc.LIMITS["lens_error_px"]
    corrected = vc.expected_position(settings) == "seen"
    drift = "visible" if corrected else "undistorted"
    result = {
        "largest_visible_error_px": worst["visible_error_px"] if enough else None,
        "largest_error_without_distortion_px": (
            max(r["undistorted_error_px"] for r in rows) if enough else None
        ),
        "limit_px": limit,
        "verdict": (
            vc.verdict(worst["visible_error_px"], limit) if enough else "not evaluated"
        ),
        "drift_after_return_px": (
            returns[-1][f"{drift}_error_px"] if returns else None
        ),
        "holds": rows,
    }
    cc.save_json(p["lens"], result)
    for row in rows:
        print(
            f"  {row['start_s']:6.1f} s | marker {row['marker_from_centre_px']:+7.0f} px from centre | "
            f"visible {row['visible_error_px']:5.2f} px"
            + ("" if corrected else f" | without distortion {row['undistorted_error_px']:5.2f} px")
        )
    if enough:
        print(
            f"  largest visible error {worst['visible_error_px']:.2f} px (limit {limit:g}): {result['verdict']}"
        )
    else:
        print(
            f"  still periods are only {spread:.0f} px apart: lens error not evaluated"
        )
    if returns:
        print(
            f"  drift after returning to the start: {result['drift_after_return_px']:.2f} px"
        )

    if enough:
        fig, ax = vc.new_figure(height=4.8)
        for name, colour, label in (
            ("visible", "a", "Visible in the composite"),
            ("undistorted", "b", "Left after removing lens distortion"),
        ):
            # The image is already corrected: only the visible error has a meaning.
            if corrected and name == "undistorted":
                continue
            ax.scatter(
                positions,
                [r[f"{name}_error_px"] for r in rows],
                s=70,
                color=vc.COLOURS[colour],
                edgecolors="white",
                linewidths=1.5,
                label=label,
                zorder=3,
            )
        vc.limit_line(ax, limit, f"Limit {limit:g} px")
        ax.set_ylim(bottom=0)
        half = settings["video_size"][0] / 2
        ax.set_xlim(-half, half)
        ax.set_title("Error at each still position, relative to the first")
        ax.set_xlabel("Marker position (px from the optical centre)")
        ax.set_ylabel("Error (px)")
        ax.legend(loc="best")
        vc.save_figure(fig, p["plots"], "lens_error.png")


if __name__ == "__main__":
    main()
