"""
detect_markers.py
=================
Step 1 of the system validation: finds the real board and the virtual marker
in every frame of a composite recording and computes where the marker should
be. Every later step reads only the output of this step.

Target position
---------------
1. The detected board corners are corrected for the lens distortion of the
   plate camera, because the CG layer is rendered without distortion.
2. A homography (the mapping between the flat board and the image) is fitted
   per frame. It contains the pan, distance and tilt of the camera.
3. The marker's place on the board plane is measured once, in the first still
   period. Projecting that fixed place through every homography gives the
   target: where a perfectly tracked marker would appear.

Because the place is taken from the first still period, a constant placement
offset is not an error. All results are changes relative to that period.

Usage
-----
    python3 system_validation/detect_markers.py --run <name> \
        --calibration <dataset> [--set key=value ...]
"""

import argparse
import os
from datetime import datetime

import cv2
import numpy as np
import pandas as pd

import validation_common as vc
from validation_common import cc


def parse_arguments():
    parser = argparse.ArgumentParser(description="Detect board and virtual marker.")
    parser.add_argument(
        "--run", required=True, help="Name of the recording, without extension."
    )
    parser.add_argument(
        "--calibration",
        required=True,
        help="Dataset whose spatial calibration holds the plate lens.",
    )
    parser.add_argument("--marker-id", type=int, default=vc.VIRTUAL_MARKER_ID)
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Runtime setting to store with the run. Repeatable.",
    )
    return parser.parse_args()


def find_video(folder, run):
    for extension in (".mp4", ".mkv", ".mov", ".avi"):
        path = os.path.join(folder, run + extension)
        if os.path.isfile(path):
            return path
    raise SystemExit(f"[ERROR] No recording named '{run}' (.mp4 or .mkv) in {folder}")


def quad_centre(quad):
    """Intersection of the diagonals: the true centre under perspective."""
    a, b, c, d = np.column_stack([quad, np.ones(4)])
    centre = np.cross(np.cross(a, c), np.cross(b, d))
    return centre[:2] / centre[2]


def side_length(quad):
    return float(np.mean(np.linalg.norm(quad - np.roll(quad, 1, axis=0), axis=1)))


def pick_virtual_marker(corners, ids, marker_id):
    """Largest detection with the given id. Clutter can be misread as any id,
    so the marker must also be larger than the board's own markers."""
    if ids is None:
        return None
    ids = ids.ravel()
    quads = [np.asarray(c, dtype=np.float64).reshape(4, 2) for c in corners]
    board_ids = cc.BOARD_COLS * cc.BOARD_ROWS // 2
    board_sides = [side_length(q) for q, i in zip(quads, ids) if i < board_ids]
    candidates = [q for q, i in zip(quads, ids) if i == marker_id]
    if not candidates:
        return None
    best = max(candidates, key=side_length)
    if board_sides and side_length(best) < 1.5 * np.median(board_sides):
        return None
    return best


def save_annotated_frame(video, index, H, K, D, frames, folder):
    """Saves one composite frame with the detected board and marker outlined."""
    capture = cv2.VideoCapture(video)
    capture.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, image = capture.read()
    capture.release()
    if not ok:
        print("  [WARN] The annotated frame could not be read from the video")
        return
    width, height = cc.BOARD_COLS * cc.SQUARE_LENGTH, cc.BOARD_ROWS * cc.SQUARE_LENGTH
    outline = np.array(
        [
            vc.distort_pixels(vc.apply_homography(H[None], corner), K, D)[0]
            for corner in ((0, 0), (width, 0), (width, height), (0, height))
        ]
    )
    row = frames.iloc[index]
    half = row["marker_side_px"] / 2
    marker = np.array([[row["marker_x"], row["marker_y"]]]) + half * np.array(
        [[-1, -1], [1, -1], [1, 1], [-1, 1]]
    )
    for points, colour, text in (
        (outline, (48, 114, 244), "Real board"),
        (marker, (224, 125, 37), "Virtual marker"),
    ):
        margin = points + 14 * np.sign(points - points.mean(axis=0))
        cv2.polylines(
            image, [np.round(margin).astype(np.int32)], True, colour, 4, cv2.LINE_AA
        )
        x, y = np.round(margin.min(axis=0)).astype(int)
        (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
        cv2.rectangle(image, (x - 2, y - h - 18), (x + w + 14, y), colour, -1)
        cv2.putText(
            image,
            text,
            (x + 6, y - 9),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "composite_frame.jpg")
    cv2.imwrite(path, image, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"  image {os.path.relpath(path, vc.BASE_DIR)}")


def main():
    args = parse_arguments()
    p = vc.run_paths(args.run)
    video = find_video(p["raw"], args.run)
    K, D = vc.load_plate_lens(args.calibration)

    settings = {}
    for item in args.set:
        key, separator, value = item.partition("=")
        if not separator or not key.strip():
            raise SystemExit(f"[ERROR] --set expects KEY=VALUE, got '{item}'")
        settings[key.strip()] = value.strip()

    board_detector = cc.create_detector()
    parameters = cv2.aruco.DetectorParameters()
    parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    marker_detector = cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(cc.ARUCO_DICT_ID), parameters
    )
    plane = cc.board_corners_3d()[:, :2]
    board_centre = np.array(
        [cc.BOARD_COLS * cc.SQUARE_LENGTH / 2, cc.BOARD_ROWS * cc.SQUARE_LENGTH / 2]
    )

    capture = cv2.VideoCapture(video)
    fps = capture.get(cv2.CAP_PROP_FPS)
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    size = (
        int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
        int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
    )
    if not fps or fps <= 0:
        raise SystemExit(f"[ERROR] Cannot read the frame rate of {video}")
    print(
        f"  video {os.path.basename(video)}: {size[0]}x{size[1]}, {fps:g} fps, about {total} frames"
    )

    rows, homographies, previous = [], [], None
    while True:
        ok, image = capture.read()
        if not ok:
            break
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        change = (
            np.inf if previous is None else float(cv2.absdiff(gray, previous).mean())
        )
        previous = gray

        marker = pick_virtual_marker(
            *marker_detector.detectMarkers(gray)[:2], args.marker_id
        )
        corners, ids = board_detector.detectBoard(gray)[:2]
        count = 0 if ids is None else len(ids)
        H = np.full((3, 3), np.nan)
        if count >= vc.MIN_BOARD_CORNERS:
            pixels = np.asarray(corners, dtype=np.float64).reshape(-1, 1, 2)
            straight = cv2.undistortPoints(pixels, K, D, P=K).reshape(-1, 2)
            fitted, _ = cv2.findHomography(plane[ids.ravel()], straight, 0)
            if fitted is not None:
                H = fitted
        homographies.append(H)
        centre = quad_centre(marker) if marker is not None else (np.nan, np.nan)
        rows.append(
            {
                "frame": len(rows),
                "time_s": len(rows) / fps,
                "repeated": change < vc.REPEAT_DIFFERENCE,
                "board_corners": count,
                "marker_x": centre[0],
                "marker_y": centre[1],
                "marker_side_px": side_length(marker) if marker is not None else np.nan,
            }
        )
        if len(rows) % 300 == 0:
            print(f"  {len(rows)}/{total} frames")
    capture.release()
    if not rows:
        raise SystemExit(f"[ERROR] No frames could be read from {video}")

    frames = pd.DataFrame(rows)
    H = np.array(homographies)
    frames[["board_x", "board_y"]] = vc.apply_homography(H, board_centre)
    if frames["board_x"].notna().sum() < fps:
        raise SystemExit(
            "[ERROR] The board was found in less than one second of video."
        )

    holds = vc.find_holds(frames, fps)
    both = (frames["marker_x"].notna() & frames["board_x"].notna()).to_numpy()
    holds = [h for h in holds if both[h[0] : h[1]].mean() > 0.8]
    if not holds:
        raise SystemExit(
            "[ERROR] No still period with both objects visible. "
            f"Start the recording with at least {vc.MIN_HOLD_S + 1:g} s of standing still."
        )
    first, last = holds[0]
    place = np.array(
        [
            np.linalg.solve(H[i], [frames["marker_x"][i], frames["marker_y"][i], 1.0])
            for i in range(first, last)
            if both[i]
        ]
    )
    place = np.median(place[:, :2] / place[:, 2:], axis=0)

    target = vc.apply_homography(H, place)
    seen = vc.distort_pixels(target, K, D)
    frames[["target_x", "target_y"]] = target  # ideal pinhole image (CG layer)
    frames[["seen_x", "seen_y"]] = seen  # same point in the real, distorted image

    os.makedirs(p["json_out"], exist_ok=True)
    frames.round(4).to_csv(p["frames"], index=False)
    offset = place - board_centre
    repeated = int(frames["repeated"].sum())
    cc.save_json(
        p["settings"],
        {
            "run": args.run,
            "analysed": datetime.now().isoformat(timespec="seconds"),
            "video": os.path.basename(video),
            "video_size": list(size),
            "fps": fps,
            "calibration_dataset": args.calibration,
            "plate_camera_matrix": K.tolist(),
            "runtime_settings": settings,
            "board": cc.board_definition(),
            "virtual_marker_id": args.marker_id,
            "marker_offset_from_board_centre_m": offset.round(4).tolist(),
            "holds_s": [[round(a / fps, 2), round(b / fps, 2)] for a, b in holds],
            "frames": len(frames),
            "repeated_frames": repeated,
            "frames_with_board": int(frames["board_x"].notna().sum()),
            "frames_with_marker": int(frames["marker_x"].notna().sum()),
        },
    )
    print(
        f"  board in {frames['board_x'].notna().mean():.1%} of frames, "
        f"marker in {frames['marker_x'].notna().mean():.1%}, repeated {repeated / len(frames):.1%}"
    )
    print(f"  {len(holds)} still periods found")
    seen_both = [i for i in range(first, last) if both[i]]
    index = seen_both[len(seen_both) // 2]
    save_annotated_frame(video, index, H[index], K, D, frames, p["plots"])
    print(f"  data  {os.path.relpath(p['frames'], vc.BASE_DIR)}")


if __name__ == "__main__":
    main()
