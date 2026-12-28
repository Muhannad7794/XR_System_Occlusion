"""
analyse_stillness.py
====================
Step 2: how much the virtual marker moves while the camera stands still.

Two different effects are reported separately:
    trembling   fast movement, visible as shaking. Changes slower than
                TREND_WINDOW_S are removed first. Reduced by smoothing.
    wander      slow movement, given as the range over the still period.
                Smoothing does not remove it; it comes from the tracking.

The real board does not move, so its own measured trembling is the noise of
the measurement. It is subtracted (as variances) from the marker's value.
"""

import argparse

import numpy as np

import validation_common as vc
from validation_common import cc


def trembling(values, window):
    residual = values - vc.moving_average(values, window)
    return float(np.std(residual))


def main():
    parser = argparse.ArgumentParser(description="Trembling and wander while still.")
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    p = vc.run_paths(args.run)
    frames, settings = vc.load_frames(args.run)
    fps = settings["fps"]
    window = vc.TREND_WINDOW_S * fps
    good = vc.usable(frames)

    holds = []
    for start_s, end_s in settings["holds_s"]:
        part = frames.iloc[int(start_s * fps) : int(end_s * fps)]
        part = part[good[part.index]]
        if len(part) < vc.MIN_HOLD_S * fps:
            continue
        entry = {"start_s": start_s, "end_s": end_s, "frames": len(part)}
        for axis in ("x", "y"):
            marker = trembling(part[f"marker_{axis}"].to_numpy(), window)
            floor = trembling(part[f"board_{axis}"].to_numpy(), window)
            entry[f"trembling_{axis}_px"] = round(
                float(np.sqrt(max(0.0, marker**2 - floor**2))), 4
            )
            entry[f"measurement_noise_{axis}_px"] = round(floor, 4)
            slow = vc.moving_average(part[f"marker_{axis}"].to_numpy(), 0.5 * fps)
            entry[f"wander_{axis}_px"] = round(float(np.ptp(slow)), 3)
        holds.append(entry)
    if not holds:
        raise SystemExit("[ERROR] No usable still period in this run.")

    longest = max(holds, key=lambda h: h["frames"])
    value = max(longest["trembling_x_px"], longest["trembling_y_px"])
    result = {
        "trembling_px": value,
        "wander_px": max(longest["wander_x_px"], longest["wander_y_px"]),
        "limit_px": vc.LIMITS["trembling_px"],
        "verdict": vc.verdict(value, vc.LIMITS["trembling_px"]),
        "evaluated_hold_s": [longest["start_s"], longest["end_s"]],
        "holds": holds,
    }
    cc.save_json(p["stillness"], result)
    print(
        f"  trembling {value:.3f} px (limit {result['limit_px']:g}): {result['verdict']}"
    )
    print(
        f"  wander    {result['wander_px']:.2f} px over {longest['end_s'] - longest['start_s']:.1f} s"
    )

    part = frames.iloc[int(longest["start_s"] * fps) : int(longest["end_s"] * fps)]
    part = part[good[part.index]]
    fig, axes = vc.new_figure(rows=2, height=5.6, sharex=True, sharey=True)
    for ax, axis, name in zip(axes, ("x", "y"), ("Horizontal", "Vertical")):
        marker, board = part[f"marker_{axis}"], part[f"board_{axis}"]
        ax.plot(
            part["time_s"],
            marker - marker.mean(),
            color=vc.COLOURS["a"],
            linewidth=2,
            label="Virtual marker",
        )
        ax.plot(
            part["time_s"],
            board - board.mean(),
            color=vc.COLOURS["b"],
            linewidth=2,
            label="Real board",
        )
        ax.set_title(f"{name} movement while the camera is still")
        ax.set_ylabel("Position change (px)")
    low, high = axes[0].get_ylim()
    reach = max(0.6, abs(low), abs(high))
    axes[0].set_ylim(-reach, reach)
    axes[0].legend(ncol=2, loc="upper right")
    axes[1].set_xlabel("Time (s)")
    vc.save_figure(fig, p["plots"], "stillness.png")


if __name__ == "__main__":
    main()
