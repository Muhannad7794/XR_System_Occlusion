"""
analyse_delay.py
================
Step 3: how late the CG layer follows the camera, and where it loses it.

Delay
-----
The target position is the camera's true motion. It is shifted in time until
it matches the marker's motion best; that shift is the delay. A positive value
means that the CG layer is late.

Slow position errors (tracking drift, small placement errors) also separate
the two curves. They are removed with a moving average before the comparison,
so only the timing remains. The motion is compared as an angle, because
pixels per degree change towards the image edge.

The value is an effective delay: an adaptive filter such as One Euro delays
slow movement more than fast movement, so runs should use similar pan speeds.

Uncertainty: the delay is also estimated in a second, independent way, from
the growth of the error with the pan speed. For a pure delay both agree. When
they differ, part of the error depends on the pan direction without being a
delay. The larger of that difference and the spread over separate parts of the
pan is reported as the uncertainty.

Lost tracking
-------------
After the delay is removed, periods with a remaining error above
LOST_ERROR_PX for at least LOST_MIN_S are listed. "held" means that the marker
stood nearly still while the camera moved, i.e. the tracking froze. These
periods are left out of the delay estimate.
"""

import argparse

import numpy as np

import validation_common as vc
from validation_common import cc

SEARCH_S = np.arange(-0.15, 0.45, 0.0025)
LOST_ERROR_PX = 9.0
LOST_MIN_S = 0.3
HELD_FRACTION = 0.35
PARTS = 4
MIN_MOTION_S = 3.0


def shifted(t, values, delay):
    return np.interp(t - delay, t, values)


def estimate_delay(t, target, marker, mask, window):
    """Time shift with the smallest remaining difference, drift removed."""
    best, best_error = np.nan, np.inf
    for delay in SEARCH_S:
        difference = marker - shifted(t, target, delay)
        difference = (difference - vc.moving_average(difference, window))[mask]
        error = difference.std()
        if error < best_error:
            best, best_error = delay, error
    return float(best), float(best_error)


def delay_from_speed(t, speed, difference, mask):
    """Delay as the slope of error against speed, with slow drift over time
    fitted as a polynomial."""
    centred = (t[mask] - t[mask].mean()) / max(np.ptp(t[mask]), 1e-6)
    terms = np.column_stack([speed[mask], np.vander(centred, 6)])
    solution, *_ = np.linalg.lstsq(terms, difference[mask], rcond=None)
    return float(-solution[0])


def runs_of(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(edges[::2], edges[1::2]))


def main():
    parser = argparse.ArgumentParser(
        description="Delay and lost tracking while panning."
    )
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    p = vc.run_paths(args.run)
    frames, settings = vc.load_frames(args.run)
    fps = settings["fps"]
    K = np.asarray(settings["plate_camera_matrix"])
    # With lens correction, the composite contains the distortion of the plate
    # lens. The marker is then compared with the distorted position (seen_x).
    corrected = settings["runtime_settings"].get("lens_correction") == "on"
    reference = "seen_x" if corrected else "target_x"
    t = frames["time_s"].to_numpy()
    good = vc.usable(frames)
    window = int(vc.TREND_WINDOW_S * fps) | 1

    def angle(column):
        filled = vc.fill_gaps(t, frames[column].to_numpy(), good)
        return np.degrees(np.arctan((filled - K[0, 2]) / K[0, 0]))

    target, marker = angle(reference), angle("marker_x")
    px_per_degree = np.radians(1.0) * K[0, 0]
    speed = np.gradient(vc.moving_average(target, 5), t)
    moving = vc.moving_average((np.abs(speed) > 0.3).astype(float), fps) > 0.2
    valid = moving & good
    if valid.sum() < MIN_MOTION_S * fps:
        print("  no panning in this run: delay not evaluated")
        return

    # Lost periods influence the estimate and the estimate defines the lost
    # periods, so both are refined together.
    lost = np.zeros(len(t), bool)
    for _ in range(4):
        delay, residual = estimate_delay(t, target, marker, valid & ~lost, window)
        remaining = (marker - shifted(t, target, delay)) * px_per_degree
        baseline = np.median(remaining[valid & ~lost])
        exceeded = (np.abs(remaining - baseline) > LOST_ERROR_PX) & good
        updated = np.zeros(len(t), bool)
        events = []
        for a, b in runs_of(exceeded):
            if b - a < LOST_MIN_S * fps:
                continue
            updated[max(0, a - window // 4) : b + window // 4] = True
            events.append((a, b))
        if (updated == lost).all():
            break
        lost = updated

    kept = np.flatnonzero(valid & ~lost)
    parts = []
    for index in np.array_split(kept, PARTS):
        mask = np.zeros(len(t), bool)
        mask[index] = True
        parts.append(estimate_delay(t, target, marker, mask, window)[0])
    second = delay_from_speed(t, speed, marker - target, valid & ~lost)
    spread = max(float(np.std(parts, ddof=1)), abs(second - delay))

    lost_periods = []
    for a, b in events:
        camera = float(np.ptp(shifted(t, target, delay)[a:b])) * px_per_degree
        virtual = float(np.ptp(marker[a:b])) * px_per_degree
        lost_periods.append(
            {
                "start_s": round(t[a], 2),
                "duration_s": round((b - a) / fps, 2),
                "largest_error_px": round(
                    float(np.abs(remaining[a:b] - baseline).max()), 1
                ),
                "camera_moved_px": round(camera, 1),
                "marker_moved_px": round(virtual, 1),
                "held": bool(virtual < HELD_FRACTION * camera),
            }
        )

    error = (frames["marker_x"] - frames[reference]).to_numpy()
    fast = kept[np.abs(speed[kept]) > 1.0]
    value = delay * 1000.0
    limit = vc.LIMITS["delay_ms"]
    result = {
        "delay_ms": round(value, 1),
        "delay_frames": round(delay * fps, 2),
        "delay_uncertainty_ms": round(spread * 1000.0, 1),
        "delay_from_speed_ms": round(second * 1000.0, 1),
        "delay_parts_ms": [round(d * 1000.0, 1) for d in parts],
        "limit_ms": limit,
        "verdict": vc.verdict(value, limit, spread * 1000.0),
        "fit_residual_px": round(residual * px_per_degree, 2),
        "pan_speed_median_deg_s": round(float(np.median(np.abs(speed[kept]))), 2),
        "pan_speed_p95_deg_s": round(float(np.percentile(np.abs(speed[kept]), 95)), 2),
        "typical_error_while_panning_px": (
            round(float(np.median(np.abs(error[fast]))), 1) if len(fast) else None
        ),
        "largest_error_while_panning_px": round(
            float(np.nanmax(np.abs(error[valid]))), 1
        ),
        "lost_tracking": lost_periods,
    }
    cc.save_json(p["delay"], result)
    print(
        f"  delay {value:.0f} ms +/- {spread * 1000:.0f} (limit {limit:g}): {result['verdict']}"
    )
    print(
        f"  error while panning: typical {result['typical_error_while_panning_px']} px, "
        f"largest {result['largest_error_while_panning_px']} px, "
        f"median speed {result['pan_speed_median_deg_s']} deg/s"
    )
    for event in lost_periods:
        kind = "marker held still" if event["held"] else "large error"
        print(
            f"  lost tracking at {event['start_s']} s for {event['duration_s']} s, "
            f"up to {event['largest_error_px']} px ({kind})"
        )

    fig, axes = vc.new_figure(rows=2, height=6.4, sharex=True)
    plotted = np.where(good, error, np.nan)
    axes[0].plot(
        t,
        np.where(good, frames[reference], np.nan),
        color=vc.COLOURS["b"],
        linewidth=2,
        label="Where the marker should be (from the real board)",
    )
    axes[0].plot(
        t,
        np.where(good, frames["marker_x"], np.nan),
        color=vc.COLOURS["a"],
        linewidth=2,
        label="Virtual marker",
    )
    axes[0].set_title("Horizontal position while panning")
    axes[0].set_ylabel("Position (px)")
    axes[0].legend(loc="best")
    axes[1].plot(t, plotted, color=vc.COLOURS["a"], linewidth=2)
    for number, event in enumerate(lost_periods):
        axes[1].axvspan(
            event["start_s"],
            event["start_s"] + event["duration_s"],
            color="#d1d1d1",
            linewidth=0,
            label="Lost tracking" if number == 0 else None,
        )
    if lost_periods:
        axes[1].legend(loc="best")
    axes[1].set_title(f"Error of the virtual marker (delay {value:.0f} ms)")
    axes[1].set_ylabel("Error (px)")
    axes[1].set_xlabel("Time (s)")
    vc.save_figure(fig, p["plots"], "delay_over_time.png")

    fig, ax = vc.new_figure(height=4.8)
    pixels_s = speed[kept] * px_per_degree
    centred = error[kept] - np.median(error[kept])
    ax.scatter(
        pixels_s,
        centred,
        s=14,
        color=vc.COLOURS["a"],
        alpha=0.35,
        linewidths=0,
        label="Video frames",
    )
    line = np.array([pixels_s.min(), pixels_s.max()])
    ax.plot(
        line,
        -delay * line,
        color=vc.COLOURS["b"],
        linewidth=2,
        label=f"Error caused by a delay of {value:.0f} ms",
    )
    ax.set_title("A delayed marker is further off the faster the camera pans")
    ax.set_xlabel("Movement of the real board in the image (px per second)")
    ax.set_ylabel("Error (px)")
    ax.legend(loc="best")
    vc.save_figure(fig, p["plots"], "delay_against_speed.png")


if __name__ == "__main__":
    main()
