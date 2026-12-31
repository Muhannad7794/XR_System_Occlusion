# XR_System_Occlusion — Offline Pipeline

This repository holds the **offline analysis and calibration pipeline** of a base-free virtual production and augmented reality (VP/AR) system. The system films a performer with a **production camera** (the *plate camera*, whose image is the plate the CG is composited into) and uses a **ZED 2i** stereo camera mounted on the same rig as camera tracker, motion-capture sensor and depth sensor. A **Jetson AGX Orin** on the rig runs the ZED; **Unreal Engine 5** on a workstation composites CG elements into the plate image in real time, so that real objects and people can hide CG objects (occlusion) and CG can react to the performer's movement.

The real-time side lives in [`XR_System_runtime`](https://github.com/Muhannad7794/XR_System_runtime). This repository produces the numbers that the real-time system depends on, and the evidence that those numbers are correct:

| Service | Question it answers | Main result |
|---|---|---|
| **Extraction** | What did each camera record, and when? | Frames, depth, confidence, per-frame timestamps |
| **Temporal alignment** | Which ZED frame was taken at the same moment as each plate frame? | Frame mapping and synchronised dataset |
| **Spatial alignment** | Where is the plate camera relative to the ZED, and what are its lens properties? | Calibration values for Unreal Engine, with validation |
| **Kinematics** | How noisy is the ZED skeleton, and how well does the 1 Euro filter clean it? | Filtered joint trajectories, movement metrics |
| **Occlusion refinement** | Which ZED depth pixels are unreliable, and where? | Confidence-gating statistics and maps |
| **System validation** | How far off is the CG in the final live image, and why? | Delay, trembling, lens error, drift and occlusion error per run, compared between runs |

Every service runs inside the same GPU Docker image and writes its plots to `data/plots/<dataset>/` (system validation: `data/plots/validation/<run>/`). The figures in this README are examples of those plots, with an explanation of how to read each one.

### Plate camera and naming

The pipeline does not depend on a particular production camera. Code, file names, plot labels and this text call it the **plate camera**, and its images the **plate** (`plate_rgb/`, `plate_frames.csv`, `plate_intrinsics.json`, `Plate_FX` …). The camera used for each dataset is declared here:

| Dataset | Plate camera | Lens | Plate path to the recording |
|---|---|---|---|
| dataset_04, dataset_05 | Sony ZV-E10 II (APS-C) | 16 mm (kit zoom at its wide end) | HDMI → capture card → OBS, MP4, 1920 × 1080, 30 fps |
| dataset_06 | Blackmagic URSA Mini Pro 12K (Super 35, 12K 16:9 window) | Sigma 24–70 mm at 24 mm | 12G-SDI → DeckLink 4K Extreme 12G → Media Express, uncompressed 10-bit AVI, 1920 × 1080, 30 fps |

The results and figures shown below are from **dataset_06** (URSA Mini Pro 12K) unless stated otherwise. Earlier results from dataset_05 are quoted where they explain a design decision.

---

## Contents

- [Plate camera and naming](#plate-camera-and-naming)
- [Getting Started](#-getting-started)
- [Recording a Dataset](#-recording-a-dataset)
- [Phase 1: Frame Extraction](#-phase-1-frame-extraction)
- [Phase 2: Temporal Alignment](#%EF%B8%8F-phase-2-temporal-alignment)
- [Phase 3: Spatial Alignment](#-phase-3-spatial-alignment)
- [Phase 4: Kinematic Extraction and Filtering](#-phase-4-kinematic-extraction-and-filtering)
- [Phase 5: Embodied Interaction — Kinematic AR](#-phase-5-embodied-interaction--kinematic-ar)
- [Phase 6: Occlusion Refinement](#-phase-6-occlusion-refinement)
- [Phase 7: System Validation](#-phase-7-system-validation)
- [Related Repositories](#-related-repositories)
- [Output Reference](#output-reference)
- [Directory Structure](#directory-structure)

---

## 🚀 Getting Started

### Requirements

- An NVIDIA GPU with a driver that supports **CUDA 12.8 or newer**: the "CUDA Version" shown by `nvidia-smi` must be 12.8 or higher.
- Docker with GPU support: Docker Desktop with the WSL 2 backend on Windows, or Docker Engine with the NVIDIA Container Toolkit on Linux.
- Internet access during the build: the ZED Python API is downloaded from Stereolabs.

### Build the image

All services share one image, `vp_ar_full_system:zed5.2`, based on `stereolabs/zed:5.2.3-devel-cuda12.8-ubuntu22.04`. The ZED SDK version matches the Jetson that records the SVO files, because an SVO written by a newer SDK may not open with an older one. The image is built once, by the `extract` service:

```bash
docker compose build extract
```

### Run a service

| Service | Runs | Mounted into the container |
|---|---|---|
| `extract` | `run_extract.sh` | `extract_frames.py`, `run_extract.sh`, `data/` |
| `sync` | `run_temporal.sh`, `check_svo.py` | `temporal_alignment/`, `run_temporal.sh`, `data/` |
| `align` | `run_spatial.sh` | `spatial_alignment/`, `run_spatial.sh`, `data/` |
| `filter` | `run_filtering.sh` | `skeleton_filtering/`, `run_filtering.sh`, `data/` |
| `occlusion` | `run_occlusion.sh` | `occlusion_refinement/`, `run_occlusion.sh`, `data/` |
| `validate` | `run_validation.sh` | `system_validation/`, `spatial_alignment/`, `run_validation.sh`, `data/` |

```bash
docker compose run --rm <service> ./<runner>.sh <dataset name>
```

The code folders are mounted, not copied, so changes to a script take effect without rebuilding the image. A persistent volume (`zed_resources`) keeps the optimised ZED depth model between runs, so it is not re-optimised in every new container.

> Run the pipeline inside the containers, not in a local Python environment: OpenCV, NumPy 2 and the ZED Python API are only installed in the image.

---

## 🎥 Recording a Dataset

A dataset is one recording session: a ZED **SVO2** file recorded on the Jetson and the **plate video** recorded at a constant frame rate from the same signal the real-time system receives (MP4, AVI or MOV; for example OBS through an HDMI capture card, or Media Express through a DeckLink). Put both in `data/raw/<dataset name>/`. If the session was recorded with the Jetson recorder (`record_zed_svo.py`), copy its logs (`<name>_timestamps.csv`, `_events.csv`, `_board.csv`, `_settings.json`) into the same folder; the extraction checks the SVO against them.

The recording protocol is what makes the offline pipeline reliable:

1. **Cover both lenses at the start and at the end** with an opaque card for 1 to 2 seconds. The dark periods are visible in both cameras and mark the moment the recording becomes usable (Phase 2).
2. **For calibration datasets, hold the ChArUco board still for 1 to 2 seconds in each pose.** Moving boards are blurred and are rejected. Cover the whole plate frame (centre, edges, corners), at several distances (about 0.6 m to 1.5 m) and tilts (up to about 30°).
3. **Use manual exposure on the ZED** (short exposure time, less motion blur). The recorder sets exposure, gain and white balance explicitly and shows the live board detection and an outline of the plate frame in a browser preview.
4. **Measure the printed board.** Printers scale pages slightly. The square length sets the metric scale of the whole calibration (Phase 3.2).

---

## 🧩 Phase 1: Frame Extraction

```bash
docker compose run --rm extract ./run_extract.sh <dataset name>
```

**What this does**

- Decodes the SVO with the ZED SDK and saves, per frame, the **rectified left image**, the **depth map** (16-bit millimetres, 0 = no depth) and the **confidence map** (1 = most reliable, 100 = least reliable).
- Decodes the plate video and saves every plate frame.
- Records the **timing** of every frame: the ZED camera timestamp from the SVO and the plate container time. Gaps in the ZED timestamps reveal frames the camera dropped during recording.
- Computes two cheap signals for every frame on a 160 × 90 grey version of the image: **luma** (average brightness) and **motion** (average change from the previous frame). Phase 2 aligns the two cameras with these signals.
- Saves the **rectified ZED intrinsics** of the session, the exact lens model of the saved ZED frames and depth maps.
- When the recorder logs are present, compares the number of frames and the timestamps of the SVO with the log.

Options: `--skip N` saves every N-th frame (signals are still computed for every frame), `--disable-self-calib` turns off the ZED's automatic recalibration while decoding.

**Checking an SVO file before extraction**

```bash
docker compose run --rm sync python3 temporal_alignment/check_svo.py --dataset <dataset name> [--full]
```

Checks that the SVO opens with the installed SDK, that it holds as many frames as the recorder logged, and that frame *k* carries the timestamp of log row *k*. `--full` decodes every frame.

---

## ⏱️ Phase 2: Temporal Alignment

```bash
docker compose run --rm sync ./run_temporal.sh <dataset name> [sync_frames.py options]
```

### The problem

The two cameras record on separate machines with separate clocks, and they do not start at the same moment. The ZED records at about 29.86 frames per second and occasionally drops a frame; the plate recording has an exact, constant 30 frames per second. To compare a plate frame with ZED data (depth, board corners, skeleton), the pipeline must know which ZED frame was taken **at the same instant**.

### The method

Each camera has its own time axis: the ZED timestamps from the SVO, and frame number ÷ 30 for the plate camera. Both clocks run in real time, so the two axes differ by a constant **offset** *b*:

```
t_zed = t_plate + b
```

The offset is measured in two independent ways, and the two results must agree:

1. **Cover events.** The card over the lenses makes both images dark. The edges of the dark periods are timed in both recordings and compared.
2. **Motion correlation.** The motion signal of both cameras (how much the image changes from frame to frame) is compared at every possible offset. The offset at which the two signals match best is the time difference. This uses thousands of frames and is the more precise estimate.

The pipeline then checks whether the offset **drifts** over the recording (one clock running slightly faster than the other) by measuring it again in 40-second windows. Drift is corrected only when it is significant. Finally, every plate frame is paired with the ZED frame closest in time. Pairs further apart than 0.6 of a frame (a ZED frame was dropped) and frames inside the dark periods are excluded. Only the **active window** between the two cover events goes into the synchronised dataset.

| Step | Script | Output |
|---|---|---|
| 1/4 | `sync_frames.py` | `frame_mapping.json`, `frame_mapping_full.json`, `frame_mapping_detail.csv`, `sync_report.json`, plots in `data/plots/<dataset>/sync/` |
| 2/4 | `smooth_frames_mapping.py` | `smoothed_frame_mapping.json`, `drift_comparison.jpg` |
| 3/4 | `compare_mappings.py` | `data/txt_output/<dataset>/mapping_comparison.txt` |
| 4/4 | `compile_dataset.py` | `data/synced/<dataset>/` and `synced_index.csv` |

Useful options of `sync_frames.py` (all can be passed to `run_temporal.sh`): `--window START END` sets the active window by hand (plate seconds), `--offset-source events|motion` or `--offset S` forces the offset, `--max-dt-ms` changes the pairing limit, `--plate-clock container` takes the plate time of every frame from the video container instead of frame number ÷ frame rate (needed when the recorder dropped frames, see 2.1), `--no-drift` never applies a drift correction, `--method dtw` runs the earlier image-similarity method (ResNet18 features with FastDTW) for comparison.

### Result — dataset_06

```bash
docker compose run --rm sync ./run_temporal.sh dataset_06 --window 12 167 --plate-clock container
```

| Quantity | Value |
|---|---|
| Plate | 5,166 frames recorded over 173.2 s at 30 fps; about 30 frames were dropped by the recorder (Media Express, uncompressed 10-bit), so the plate time is taken from the container (`--plate-clock container`) |
| ZED | 5,339 frames, 179.0 s, 29.86 fps, 12 frames missing in 9 gaps |
| Offset *b* | +4356.8 ms (motion correlation, r = 0.980, next best 0.59) |
| Drift | 62 ± 26 ppm, 7.4 ms over the analysed span, every window within ±6 ms of the global offset: not applied |
| Active window | Plate 12.0 s to 167.0 s, set by hand (`--window 12 167`): only the opening cover event was recorded |
| Mapped pairs | 4,637 (6 plate frames without a ZED frame within 20 ms, at dropped ZED frames) |
| Pairing residual | median 8.4 ms, maximum 19.3 ms |

**Frames dropped by the plate recorder.** In a first run, with the plate time computed as frame number ÷ 30, the drift check found the offset stable for 100 s and then jumping by more than 100 ms, and a linear drift of 1362 ppm was fitted and applied. The cause was not a clock: the recorder had skipped about 8 frames at plate frame 3614 and about 20 near the end, and every later frame number pointed to an earlier moment than it showed. The container stores the real presentation time of every frame, including the gaps, so `--plate-clock container` removed the jumps (the run above). For the dataset_05 recording (MP4 through OBS) both clocks agree.

### Plots

**Luma and cover events** — `sync/sync_luma.png`

![Luma and cover events](docs/assets/temporal/sync_luma.png)

> The average brightness of every frame over time, for the plate camera and for the ZED (the ZED curve shifted by the measured offset). The grey band is the dark period where the lenses were covered; the green dashed lines mark the active window. When the offset is correct, the two curves rise and fall together over the whole recording, so this plot is the first visual check of the synchronisation. In dataset_06 the plate's cover shows as two dark segments (the card was briefly lifted), the ZED's as one, so the cover events could not be paired and the offset comes from the motion correlation alone.

**Motion correlation** — `sync/sync_correlation.png`

![Motion correlation](docs/assets/temporal/sync_correlation.png)

> How well the two motion signals match (correlation *r*, 1 = identical) for every candidate offset. Left: a coarse search over ±30 s finds one clear peak. Right: a fine search around that peak in 0.5 ms steps; the red line is the measured offset. A single high, narrow peak (here r = 0.980, the next-best candidate only 0.59) means the offset is unambiguous.

**Drift check** — `sync/sync_drift.png`

![Drift check](docs/assets/temporal/sync_drift.png)

> The offset measured separately in windows along the recording, relative to the global offset. If one clock ran faster, the points would form a slope. The green band is ±half a plate frame: as long as the points stay inside it, a single constant offset pairs every frame correctly. The red line is the fitted drift; its label says whether it was applied.

**Pairing residuals** — `sync/sync_residuals.png`

![Pairing residuals](docs/assets/temporal/sync_residuals.png)

> For every mapped plate frame, the time difference between the moment it was taken and the ZED frame it was paired with. The ZED records slightly slower than 30 fps, so the difference sweeps evenly between 0 and about half a frame (±17 ms), and no pair exceeds the 20 ms limit.

**Frame offset over the recording** — `drift_comparison.jpg`

![Drift comparison](docs/assets/temporal/drift_comparison.jpg)

> The difference between the plate frame number and the paired ZED frame number. It grows steadily because the ZED records slightly fewer frames per second (about one frame every 9 s), and it steps where either camera dropped frames: the shaded step near plate frame 3,600 is the recorder skipping about 8 plate frames. Frame numbers are not times, so this plot is not a drift measurement; the drift check above is. The red curve is the median-filtered mapping that is compiled into `data/synced/`. With the time-based method the mapping only ever increases, and a median filter leaves such a sequence unchanged, so the two curves coincide. The filter matters only for the legacy DTW method, whose mapping jitters.

### 2.1 Known limits and the valid frame window

- The time-based method needs **one shared event visible to both cameras** (the cover events) or enough scene motion for the correlation. A recording of a static scene without cover events cannot be aligned.
- Only the **active window** between the first and last cover event is compiled. The mapping of the whole overlap is kept in `frame_mapping_full.json`. Without cover events, `--allow-full-overlap` uses the whole overlap as the window, or `--window START END` sets it by hand.
- **Dropped ZED frames are excluded, not interpolated.** The 6 plate frames without a ZED partner in dataset_06 are missing from `data/synced/`.
- **Frames dropped by the plate recorder** break the default plate time axis (frame number ÷ frame rate) and show as offset jumps in the drift check. `--plate-clock container` uses the container's frame times instead; it stops with an error if the container has no usable times. Recording to a compressed format (ProRes, DNxHR) instead of uncompressed avoids most drops.

---

## 📐 Phase 3: Spatial Alignment

```bash
docker compose run --rm align ./run_spatial.sh <dataset name> [zed_intrinsics.json] [--plate-model NAME] [--method joint|fixed] [--from-step N] [--square-mm MM]
```

### The problem

The ZED measures depth from its own position, but the CG is shown in the plate image. To use a ZED depth value in the plate image, the system must know:

- the **intrinsics** of each camera: focal length *f* (how strongly the lens magnifies, in pixels) and principal point *(cx, cy)* (the pixel where the optical axis meets the image);
- the **extrinsics**: the rotation *R* and translation *T* that move a point from the ZED's coordinate frame into the plate camera's (`X_plate = R · X_zed + T`).

These are measured with a **ChArUco board**: a checkerboard with coded markers, so that every corner can be identified even when part of the board is hidden. Because the size of the board is known, every view gives a set of corners whose 3D positions are known and whose 2D positions are detected in the image.

### 3.1 How the pipeline is built

The pipeline is designed so that errors cannot hide inside each other:

- **The ZED intrinsics are not estimated.** The ZED SDK rectifies every image onto a virtual distortion-free camera and computes depth on the same grid, so its intrinsics are read from the SDK and used as they are.
- **The plate camera lens is first estimated from plate frames alone** (step 2), where the board can also be close to the camera or at the edges of the frame that the ZED does not share. This gives the starting values and a plate-only check.
- **The plate camera intrinsics are then solved together with the extrinsics** (step 4, `--method joint`, the default). From one camera alone, focal length and board distance trade off: a board seen nearly face-on looks the same with a longer focal length further away as with a shorter one closer by. The ZED sees the same boards at metric distances (its intrinsics come from the SDK and the board size is measured), so solving everything together pins the plate focal length to real distances. The distortion model is chosen by cross-validation on the corner transfer error.
- **The earlier method is kept** (`--method fixed`): both cameras' intrinsics held fixed and only *R* and *T* solved. It is correct only when step 2 measured the focal length well, which needs strongly tilted board views; with mostly face-on views the translation absorbs the focal-length error and the result is right only near one distance and the image centre. On dataset_06 the fixed method gave a held-out error of 16.3 px (Poor), the joint method 0.56 px above the floor (Good), from the same frames (3.6).
- **Every result is tested on views it was not fitted on** (held-out views), and against the ZED's own depth measurement.

A **hold** is a run of consecutive frames in which the board is still (the board corners move less than 1.5 plate pixels between frames). Each hold contributes at most one view, so a long pause in one pose does not count many times. Views are ordered by **diversity** (position in the frame, distance, tilt), and every fourth view is held back for testing, so that both sets span the whole recording.

| Step | Script | What it does |
|---|---|---|
| 0 | `print_zed_intrinsics.py` | Reads the rectified ZED intrinsics from the SDK |
| 1 | `inspect_detections.py` | Detects the board in every synced frame and marks usable and still frames |
| 2 | `calibrate_plate_intrinsics.py` | Fits the plate camera lens, compares distortion models on held-out views |
| 3 | `pick_frames.py` | Selects diverse stereo pairs, splits them into calibration and held-out sets |
| 4 | `stereo_calibrate.py` | Solves *R* and *T* together with the plate camera intrinsics (or *R* and *T* alone with `--method fixed`), with outlier rejection and a bootstrap uncertainty |
| 5 | `validate_calibration.py` | Tests the calibration on held-out pairs and through the ZED depth |
| 6 | `apply_calibration.py` | Prints the values for Unreal Engine |

**Options**

| Option | Effect |
|---|---|
| `zed_intrinsics.json` (2nd argument) | Use intrinsics written on the Jetson with `print_zed_intrinsics.py --live --out zed_live.json`, so the calibration uses exactly the live camera's values |
| `--plate-model NAME` | Fix the plate camera lens model (`pinhole`, `k1`, `k1_k2`, `k1_k2_tangential`, `k1_k2_k3_tangential`) in steps 2 and 4 instead of selecting it. Use `pinhole` for a camera that corrects its lens distortion internally |
| `--method joint\|fixed` | Step 4 method. `joint` (default) solves the plate camera intrinsics together with *R* and *T*; `fixed` holds the step 2 intrinsics fixed |
| `--from-step N` | Start at step N and reuse earlier outputs |
| `--square-mm MM` | Measured board square length in millimetres (overrides the value in `calib_common.py`) |

### 3.2 The board

| Property | Value |
|---|---|
| Layout | 11 × 8 squares (10 × 7 inner corners, 70 in total), legacy pattern |
| Markers | ArUco `DICT_4X4_50`, marker length = 0.75 × square length |
| Square length | **28.36 mm measured** (design value 28 mm; the print is 1.3 % larger) |

Every distance the calibration reports inherits the square length. Measure the printed board across all 11 squares of one row with a steel ruler, divide by 11, and set the result with `--square-mm` or `MEASURED_SQUARE_MM` in `spatial_alignment/calib_common.py`. Changing it requires re-running from step 2. The validation reports a **scale check** that detects a wrong square length (3.5).

### 3.3 Step 1 — Board detection

Detects the board in every synced plate camera and ZED frame. A view is **usable** when it has at least 15 corners and those corners span at least 25 % of the board area; a usable view is **still** when the board barely moved. Outputs: `detections.json.gz`, `detection_summary.json`.

**Detection over the recording** — `spatial/detection_timeline.png`

![Detection timeline](docs/assets/spatial/detection_timeline.png)

> The number of board corners found in every frame (top: Plate camera, bottom: ZED), out of 70. Orange dots are usable frames in which the board moves; green dots are usable and still, the candidates for calibration. The red dashed line is the 15-corner minimum. In dataset_06 the plate camera sees almost all 70 corners throughout. The ZED loses corners in the second half, where the board is 1.3 to 1.6 m away and towards the frame edges: the ZED's wider lens makes the board smaller in its image. The pipeline copes because it needs only a minimum number of well-spread corners, not the whole board.

### 3.4 Step 2 — Plate camera intrinsics

Fits five lens models, from a pure **pinhole** (no distortion) to five distortion coefficients, on 40 plate views, and scores each on the held-out views. The result is the plate-only check of the lens and the starting point of step 4, which solves the lens again together with the ZED.

Dataset_06: 752 still plate frames, 65 distinct poses (40 calibration, 25 held out), 0.75 to 1.62 m, tilt up to 28°. The selected `k1` model reaches 0.65 px on held-out views, but with fx = 2067 px and a pincushion term (k1 = +0.10), where the joint solve of step 4 finds fx = 1883 px with barrel distortion. From plate views that are mostly face-on, focal length and board distance trade off, and inside a small board patch radial distortion looks like a change of scale; a low plate-only error does not prove the focal length. The same happened with dataset_05 (Sony ZV-E10 II, in-camera distortion correction), where the distortion models found a 14 % longer focal length than the optics, and the model was fixed to `pinhole` with `--plate-model pinhole`.

**Model comparison** — `spatial/plate_intrinsics_models.png`

![Plate camera distortion models](docs/assets/spatial/plate_intrinsics_models.png)

> The reprojection error of each lens model: how far, on average, the detected corners lie from where the fitted model predicts them. Light bars are the views used for fitting; dark bars are held-out views. A model that fits its own views much better than new views is overfitting. Here every model generalises (light and dark bars are close), and all five lie within 0.07 px of each other: from the plate views alone the models cannot be told apart, which is why step 4 selects the model again with the ZED's help.

**Corner coverage** — `spatial/plate_intrinsics_coverage.png`

![Plate camera intrinsics coverage](docs/assets/spatial/plate_intrinsics_coverage.png)

> Every board corner used in this step, drawn at its position in the plate image (green: calibration views, orange: held-out views). A lens model is only trustworthy where it has seen corners. Corners reaching the edges and corners of the frame are what constrain distortion and focal length.

**Distortion left out at runtime** — `spatial/plate_runtime_displacement.png`

![Plate camera runtime displacement](docs/assets/spatial/plate_runtime_displacement.png)

> Unreal Engine's cameras are pinhole cameras. This map shows, for every pixel, how far the lens model would place a point compared with that pinhole camera, which is the error that remains if the distortion is not applied. The runtime has applied it since December 2026 (3.8). With the joint method step 4 replaces this map with the map of the lens it solved. For dataset_06 (Sigma 24–70 mm at 24 mm, barrel distortion) it is zero at the centre, 27 px at the edge of the central 80 % and 40 px in the frame corners. For dataset_05 the model was the pinhole and the map was zero.

### 3.5 Step 3 — Stereo pair selection

Pairs frames in which **both** cameras see the board and the board is still, groups them into holds, and orders them by diversity. Dataset_06: 736 still pairs, 65 distinct poses, 40 for calibration and 25 held out, at 0.64 to 1.42 m from the ZED and up to 26° tilt. The selected frames are copied to `data/picked_for_alignment/` and `data/picked_for_validation/`. Output: `pair_selection.json`.

**Selected stereo pairs** — `spatial/pair_selection_features.png`

![Pair selection features](docs/assets/spatial/pair_selection_features.png)

> Each dot is one selected board pose (green: calibration, orange: held-out). Left: where the board centre was in the plate image. Middle: distance from the ZED against tilt. Right: the direction in which the board faced. A good set spreads in all three panels. Distance matters most: errors in rotation and translation can only be told apart when the board was seen at several distances.

### 3.6 Step 4 — Extrinsics

**Joint method (default).** One least-squares fit over both cameras' corners: every pair has one board pose that must explain the ZED corners and the plate corners at the same time. The ZED intrinsics stay fixed; the plate camera's focal lengths, principal point and lens distortion are solved with *R* and *T*, starting from the step 2 values. The distortion model is selected by 5-fold cross-validation over the calibration pairs on the corner transfer error (the quantity step 5 grades), choosing the simplest model within 2 % of the best; `--plate-model` fixes it instead. Pairs with an error far above the rest are removed once and the solve is repeated. A **bootstrap** (100 re-solves on random resamples of the pairs) gives the uncertainty of *R*, *T* and the plate intrinsics. Output: `spatial_calibration.json`, which also records the plate intrinsics that were used, next to the step 2 values.

**Fixed method** (`--method fixed`). OpenCV's stereo calibration with both cameras' intrinsics fixed; six unknowns. Dataset_05 was calibrated with it (stereo fit 1.189 px, translation within 0.6 cm of a tape measurement), because step 2 measured that camera's focal length well.

**Dataset_06, both methods on the same 40 pairs:**

| Quantity | Fixed method (step 2 lens) | Joint method |
|---|---|---|
| Plate lens | fx 2067.5, fy 2058.6, cx 981.8, cy 559.6 px; k1 = +0.101 | fx 1883.2, fy 1880.6, cx 964.4, cy 557.4 px; k1 −0.261, k2 +0.841, p1 +0.0013, p2 +0.0001, k3 −1.020 |
| Stereo fit RMS | 5.440 px over 39 pairs | **0.696 px** over 39 pairs |
| Per-pair rotation spread | median 6.36° | **0.51°** |
| Translation ZED → plate | −5.75, +5.87, +19.27 cm | **−6.05, +5.92, +3.98 cm** |
| Rotation (rotation vector) | −1.10°, −0.53°, −0.04° | **−1.195°, +0.152°, 0.000°** |
| Bootstrap uncertainty | 4.6 / 1.8 / 6.1 mm, 0.29° | **0.2 / 0.1 / 0.4 mm, 0.13°**; fx ± 1.9 px |
| Held-out validation (step 5) | 16.3 px, Poor | **0.93 px, Good** |

Model selection (5-fold cross-validated corner transfer): pinhole 3.55 px, k1 1.44 px, k1_k2 1.03 px, k1_k2_tangential 1.02 px, k1_k2_k3_tangential **0.99 px** (selected). The pinhole is clearly worse: the URSA image carries the lens's distortion. The joint focal length corresponds to 24.85 mm on the 25.34 mm wide 12K 16:9 sensor window, against the lens's nominal 24 mm.

### 3.7 Step 5 — Validation

The validation asks how well the calibration **predicts** new data, from the easiest test to the one the live system faces:

| Measurement | Meaning | dataset_06 (calibration · held-out) |
|---|---|---|
| Plate camera alone (step 2) | Lens model fitted to plate views; nothing from the ZED involved | 0.652 px held-out |
| Stereo fit (step 4) | How well the solved geometry fits the views it was solved on | 0.696 px |
| Plate floor | Best any calibration could reach on these corners: the board pose fitted to the plate corners alone | 0.81 · 0.74 px |
| Corner transfer | Board pose seen by the ZED, moved with *R* and *T*, drawn into the plate image, compared with the plate camera's detections | 0.98 · 0.93 px |
| Excess over the floor | √(transfer² − floor²): the part added by the ZED-to-plate chain | 0.55 · 0.56 px |
| **End-to-end** | ZED depth at each corner, moved with *R* and *T*, drawn into the plate image: the path the live system uses | **1.07 · 1.23 px** |
| Pinhole runtime, end-to-end | The same, with the lens distortion left out, as in the runtime before the lens correction | 13.4 · 11.4 px |

All errors are in plate pixels (1 px ≈ 0.5 mm at 1 m for fx = 1883 px). Two **checks** accompany the numbers:

- **Scale check:** the ratio between the ZED's measured depth and the board distance computed from the board's size. **0.9945** for dataset_06: the ZED depth reads 0.55 % shorter than the board geometry, just outside the 0.5 % tolerance (square implied by the depth: 28.20 mm instead of 28.36 mm). For dataset_05 it was 1.0009; with the design square length (28 mm) it had been 1.013, which revealed that the print was 1.3 % larger than designed.
- **Runtime bias check:** the largest average offset of the end-to-end error in any distance band, the systematic shift visible along occlusion edges. **0.77 px** for dataset_06 (limit 1 px), so the 0.55 % scale difference is not visible in the composite at these distances.

The calibration is **graded on the excess over the floor**, because only that part can be improved by a better calibration: below 0.5 px Excellent, 1 px Good, 2 px Acceptable, otherwise Poor. Dataset_06 is graded **Good** (0.56 px held-out excess); dataset_05 was graded Acceptable (1.53 px). The last row of the table shows why the runtime has to apply the lens distortion. Phase 7 measures its effect in the live composite, before and after the correction.

**Reprojection error analysis** — `spatial/reprojection_error_analysis.png`

![Reprojection error analysis](docs/assets/spatial/reprojection_error_analysis.png)

> Left: how far each predicted corner landed from the detected corner, for all corners (green: calibration pairs, orange: held-out pairs). Right: the error of each pair as a bar, with a black dot for that pair's plate floor. Where a bar is much taller than its dot, the ZED-to-plate chain added error; where they are close, the error is already present in the plate image itself (detection noise, lens model).

**Error against distance** — `spatial/error_vs_distance.png`

![Error against distance](docs/assets/spatial/error_vs_distance.png)

> The error of each pair against how far the board was from the ZED. A: corner transfer; B: end-to-end through the ZED depth. A calibration error caused by a wrong translation grows towards the camera; a rotation error does not depend on distance. In dataset_06 every pair stays between 0.5 and 2 px at every distance from 0.64 to 1.43 m, with no trend towards the camera.

**Signed bias against inverse distance** — `spatial/bias_vs_inverse_distance.png`

![Bias against inverse distance](docs/assets/spatial/bias_vs_inverse_distance.png)

> The average *direction* of the error of each pair (x: horizontal, y: vertical) against 1/distance. Random errors average out; a consistent shift points to a cause. A translation error shifts the image in proportion to 1/distance, so it appears as a **slope**; a rotation or principal-point error appears as a constant offset. The fitted line converts the slope into the implied translation error ("dT"). For dataset_06 the slopes correspond to 0.0 to 0.4 mm, so the translation is effectively exact. With the fixed method the same plot showed offsets of ±20 px and more, changing with distance and image side: the signature of a focal-length error.

**Depth scale check** — `spatial/depth_scale_check.png`

![Depth scale check](docs/assets/spatial/depth_scale_check.png)

> For each pair, the ZED's measured depth divided by the distance computed from the board's known size. 1.0 means the two agree. In dataset_06 the points scatter between 0.985 and 1.008, with a median of 0.9945 and a slight decrease with distance. A ratio consistently away from 1.0 means either the board square length or the ZED depth scale is wrong; the validation then prints the square length that would make the two agree.

**Error across the plate frame** — `spatial/error_across_plate_frame.png`

![Error across the plate frame](docs/assets/spatial/error_across_plate_frame.png)

> The error of every corner against its distance from the plate camera's principal point (0 = image centre, about 1100 px = frame corner). The lines are averages per band. Blue, with the full lens model: about 1 px across the whole range the corners cover, up to 950 px from the centre, so the lens model holds out to the frame edges. Red, with the distortion left out: equal at the centre, then growing to about 27 px at 900 px. The lens correction of the runtime closes this gap.

**Corner coverage** — `spatial/corner_coverage_plate_rgb.png`, `spatial/corner_coverage_zed_rgb.png`

| Plate camera | ZED |
|:---:|:---:|
| ![Plate corner coverage](docs/assets/spatial/corner_coverage_plate_rgb.png) | ![ZED corner coverage](docs/assets/spatial/corner_coverage_zed_rgb.png) |

> Every corner of the selected stereo pairs, drawn at its position in each camera. The plate camera coverage reaches the frame edges; the ZED coverage occupies the centre of the ZED image, because the ZED's wider lens sees the same board smaller and closer to its centre. This is expected: the calibration needs corners spread across the *plate camera* frame, which is where the result is used.

### 3.8 Step 6 — Values for Unreal Engine

Unreal Engine reads the values from one place, the asset `DA_SpatialCalibration`. After a new calibration, copy `data/json_output/<dataset>/spatial_calibration.json` into the `Calibration/` folder of the Unreal project and press **Import From Json** in the asset. The depth reprojection, the lens correction, the field of view of the CG cameras and the position of the tracked camera all take their values from it, so nothing is typed in by hand.

`apply_calibration.py --ue5` prints the same values for checking (`--sensor-width-mm` adds the CineCamera focal length for a given filmback). For dataset_06, W × H = 1920 × 1080:

| Used for | Value | How it is derived |
|---|---|---|
| Plate camera intrinsics | 1883.1573, 1880.5793, 964.3626, 557.4134 | Joint plate camera matrix from `spatial_calibration.json` |
| ZED intrinsics | 1049.5625, 1049.5625, 978.7469, 544.0296 | ZED SDK rectified intrinsics |
| Rotation ZED → plate camera | X −1.1947, Y +0.1519, Z −0.0016 | *R* as Euler angles (R = Rz·Ry·Rx); `M_ZED_DepthReproject` receives it as `R_Row0–2` |
| Translation ZED → plate camera | X −0.060452, Y +0.059218, Z +0.039815 | *T* (OpenCV axes, metres) |
| Plate lens distortion (k1, k2, p1, p2, k3) | −0.26096, +0.84144, +0.00131, +0.00012, −1.01984 | Used by the reprojection and by `MF_PlateLensCorrection` in the compositing materials |
| Lens offset of the tracked camera, location | X −4.09, Y +6.06, Z +5.84 cm | Plate camera optical centre in the ZED's Unreal axes (X forward, Y right, Z up) |
| Lens offset of the tracked camera, rotation | X (Roll) −0.002°, Y (Pitch) +1.195°, Z (Yaw) −0.152° | Plate camera orientation in the same axes |
| CineCamera focal length | 24.854 mm (filmback 25.341 × 14.254 mm, the URSA 12K 16:9 window) | f_mm = f_x × sensor width ÷ W; 16:9 sensor height = width × H ÷ W |
| Field of view of a pinhole camera | 54.02° | 2 × atan(W ÷ (2 f_x)) |
| Field of view of the CG cameras | 57.5°, rendered at 2064 × 1161 | Wider than the pinhole value, because the corners of the plate show slightly more of the scene than a perfect lens would. `ADepthReprojectionActor` calculates it |

The CG cameras render without distortion. `MF_PlateLensCorrection` then bends their image into the shape of the plate and includes the offset of the optical centre.

### 3.9 Legacy diagnostic

`diagnose_detection.py` tries ArUco dictionary and board-size combinations on a few frames to identify an unknown board. It is not part of `run_spatial.sh`.

---

## 🦴 Phase 4: Kinematic Extraction and Filtering

With the cameras spatially calibrated, Phase 4 extracts the performer's 3D skeletal data from the ZED SVO recording, denoises each joint trajectory using the 1 Euro Filter, and computes the LMA Expansiveness metric as a proxy for the performer's use of kinesphere space.

```bash
docker compose run --rm filter ./run_filtering.sh <dataset name>
docker compose run --rm filter ./run_filtering.sh <dataset name> --joint <joint_name> --axis <x|y|z>
```

Default: `--joint right_wrist --axis x`. Any of the 38 BODY_38 joint names are valid (e.g., `pelvis`, `left_wrist`, `right_knee`, `spine_2`).

**[1/2] `extract_kinematics.py`** — Opens the raw `.svo` file from `data/raw/<dataset>/` using the ZED SDK and runs the `HUMAN_BODY_ACCURATE` body tracking model in `BODY_38` format. For every frame where the pelvis root joint is confidently tracked, it writes one row of 3D world-space coordinates for all 38 joints to a CSV file.

The 38 joints extracted (BODY_38 format):

> `pelvis` · `spine_1` · `spine_2` · `spine_3` · `neck` · `nose` · `left_eye` · `right_eye` · `left_ear` · `right_ear` · `left_clavicle` · `right_clavicle` · `left_shoulder` · `right_shoulder` · `left_elbow` · `right_elbow` · `left_wrist` · `right_wrist` · `left_hip` · `right_hip` · `left_knee` · `right_knee` · `left_ankle` · `right_ankle` · `left_big_toe` · `right_big_toe` · `left_small_toe` · `right_small_toe` · `left_heel` · `right_heel` · `left_hand_thumb_4` · `right_hand_thumb_4` · `left_hand_index_1` · `right_hand_index_1` · `left_hand_middle_4` · `right_hand_middle_4` · `left_hand_pinky_1` · `right_hand_pinky_1`

**Output: `raw_skeleton_data.csv`** — 115-column flat table (1 frame index + 38 joints × 3 axes). All coordinates are in **millimetres** in ZED world space:

```
frame_idx, pelvis_x, pelvis_y, pelvis_z, spine_1_x, spine_1_y, spine_1_z, ..., right_hand_pinky_1_x, right_hand_pinky_1_y, right_hand_pinky_1_z
0,  -486.42,  375.43, 1715.04,  -569.30,  329.02, 1699.13, ...,  312.45, -88.12, 2198.30
1,  -491.15,  379.24, 1714.81,  -601.54,  348.78, 1781.67, ...,  314.10, -87.55, 2201.77
```

> Rows are only written for frames where the pelvis joint is not `NaN`; frames where the performer is fully out of frame are skipped. The `frame_idx` column matches the original ZED SVO frame number, not a sequential row counter.

**[2/2] `validate_kinematics.py`** — Reads the raw CSV, applies the **1 Euro Filter** to denoise the target joint, computes the **LMA Kinesphere Expansiveness** metric frame by frame, and saves two diagnostic plots.

**1 Euro Filter parameters:** `fps` 30, `min_cutoff` 1.0 Hz, `beta` 0.05, `d_cutoff` 1.0 Hz.

> The 1 Euro Filter is a low-pass filter whose cutoff frequency rises with the speed of the signal. `min_cutoff` controls jitter suppression at rest; lower values smooth more. `beta` controls how quickly the cutoff rises during fast movement; higher values reduce lag at the cost of some noise.

**1 Euro noise reduction** — `kinematics/1Euro_noise_reduction_{joint}_{axis}.png`

![1 Euro noise reduction, right wrist x](docs/assets/kinematics/1Euro_noise_reduction_right_wrist_x.png)

> Top (red): the raw ZED coordinate of the selected joint and axis over time. Bottom (blue): the same signal after the 1 Euro Filter, on the same scale. Read it in two places: where the joint is at rest, the filtered curve should be free of the fine jitter of the raw one; where the joint moves fast, the filtered curve should follow the raw one without a visible delay. Too much remaining jitter calls for a lower `min_cutoff`; a visible delay calls for a higher `beta`.

![1 Euro noise reduction, spine_2 y](docs/assets/kinematics/1Euro_noise_reduction_spine_2_y.png)

> The same comparison for the vertical axis of `spine_2`. The spine moves far less than a wrist, so a larger share of its raw signal is sensor noise, which makes the effect of the filter at rest easier to see.

**LMA expansiveness** — `kinematics/lma_expansiveness.png`

![LMA expansiveness](docs/assets/kinematics/lma_expansiveness.png)

> The largest distance from `spine_2` to either wrist, over time, in millimetres: a proxy for how far the performer reaches into the space around the body (the *kinesphere* in Laban Movement Analysis). Peaks are wide reaching gestures; valleys are arms held close to the body. It is computed from the raw wrist positions to keep the full range of the gesture.

The 1 Euro Filter parameters validated here are the same parameters applied at runtime inside the Unreal Engine C++ component that denoises the live ZED skeleton.

---

## 🕺 Phase 5: Embodied Interaction — Kinematic AR

Phase 5 extends the compositing pipeline into a live action-perception coupling system. The performer's movement qualities, derived from the filtered 38-joint skeletal stream, drive the behaviour of foreground CG elements rendered in Unreal Engine 5. The system is grounded in Laban Movement Analysis (LMA) and computes four continuous descriptors from the live ZED body tracking data at 30 Hz. It is implemented in the runtime repository; this section summarises it.

The Embodied Interaction layer operates in two switchable modes with no level reload required:

- **Compositing Mode** — CG elements behave as depth-occluded compositing objects only. No interaction logic is active.
- **Interactive Mode** — The full EI layer activates. CG elements respond to the qualitative character of the performer's movement in real time.

### 5.1 The Four LMA Descriptors

| Descriptor | LMA Factor | Computation | Output Target |
|---|---|---|---|
| **Effort** | Time: Sudden ↔ Sustained | Weighted RMS velocity of key limb joints | Niagara: particle emission rate and velocity |
| **Expansiveness** | Space: Expanded ↔ Contracted | Maximum wrist-to-spine_2 distance | MPC: WPO surface deformation frequency + RadialForce radius |
| **Weight** | Weight: Strong ↔ Light | Acceleration magnitude across key joints | MPC: WPO surface bend amplitude |
| **Flow** | Flow: Free ↔ Bound | Rolling standard deviation of velocity delta | Niagara: attractor strength + MPC: surface noise scale |

The force field distributes along the direction vector from `spine_2` to the furthest wrist, not omnidirectionally: a forward arm thrust pushes the CG grid forward; a lateral sweep pushes it laterally. The magnitude is governed by the quality descriptors.

### 5.2 The Eight LMA Action Drives

The four descriptors combine to produce the eight canonical LMA Action Drives as continuous regions rather than discrete classes. The system positions the movement continuously within the four-dimensional Effort space.

| Action Drive | Time | Weight | Space | Flow | CG Grid Response |
|---|---|---|---|---|---|
| **Punch / Thrust** | Sudden | Strong | Contracted | Bound | Forceful tight implosion, spike rebound |
| **Slash** | Sudden | Strong | Expanded | Free | Maximum scatter, turbulent surface, dense particles |
| **Wring** | Sustained | Strong | Expanded | Bound | Slow outward stretch with weight, wide arc bends |
| **Press** | Sustained | Strong | Contracted | Bound | Deliberate inward compression, deep smooth bends |
| **Flick** | Sudden | Light | Expanded | Free | Light scatter, brief surface flutter, fast sparse particles |
| **Dab** | Sudden | Light | Contracted | Bound | Small precise burst, minimal deformation |
| **Float** | Sustained | Light | Expanded | Free | Slow outward drift, gentle undulation, sparse particles |
| **Glide** | Sustained | Light | Contracted | Bound | Tight stable formation, smooth surfaces, calm field |

### 5.3 CG Element Design — Particle Grid

The demonstration scenario places the performer at the centre of a three-dimensional grid of physics-simulated cubes in the LED volume, anchored to the performer's pelvis. The grid demonstrates all three technical pillars of the system at once:

- **Compositing and occlusion:** cubes in front of the performer cover the body; cubes behind are hidden by it. A moving camera continuously renegotiates these depth relationships.
- **Embodied interaction:** cube surfaces deform and scatter in response to movement quality.
- **Perceptual legibility:** gaps between cubes keep the performer visible, so compositing and interaction are readable in a single frame.

### 5.4 Runtime Architecture

**`UKinematicDescriptorComponent`** reads the live ZED LiveLink BODY_38 subject every tick, applies the 1 Euro Filter, computes the four LMA descriptors, runs the adaptive output curve (dead zone + saturation sigmoid), and writes the results to `MPC_KinematicAR` and the Niagara component.

**`UProximityDispatchComponent`** reads the pelvis position every tick and writes a normalised `PerformerProximity` value to each registered AR mesh, driving a contact deformation that is active in both modes.

| `MPC_KinematicAR` parameter | Written by | Controls |
|---|---|---|
| `ExpansivenessLevel` | `UKinematicDescriptorComponent` | WPO deformation frequency, RadialForce radius |
| `WeightLevel` | `UKinematicDescriptorComponent` | WPO surface bend amplitude |
| `FlowLevel` | `UKinematicDescriptorComponent` | WPO surface noise scale |
| `SystemMode` | `UProximityDispatchComponent::SetSystemMode()` | Gates WPO channels 2 and 3 in all AR materials |

| `NS_KinematicAR` user parameter | Controls |
|---|---|
| `User.EffortLevel` | Particle emission rate and initial velocity |
| `User.FlowLevel` | Mutual attractor strength between grid cubes |

### 5.5 Smoothing Models as Artistic Parameters

On top of the 1 Euro Filter, the output descriptors pass through an adaptive interpolation stage. Three mapping models are selectable at runtime via the `EAdaptiveModel` enum. The choice defines the expressive relationship between the performer and the AR environment:

| Model | LMA Quality | Dance Tradition |
|---|---|---|
| **Linear** | Sustained + Bound | Classical Ballet, Cecchetti, RAD, Neoclassical |
| **Sigmoid** | Transitional + Free | Contemporary, Limón, Contact Improvisation, Cunningham |
| **Piecewise** | Sudden + Strong, Bound between states | Hip-Hop, Flamenco, Butoh, Breaking |

---

## 🎭 Phase 6: Occlusion Refinement

### What occlusion is, and what can go wrong

For every pixel of the plate image, the composite must decide whether the real scene or the CG object is closer to the camera. The real distance comes from the ZED depth map; the CG distance comes from Unreal Engine. When the real surface is closer, the camera image is shown (the performer hides the CG); otherwise the CG is shown.

Errors in the ZED depth map appear in two ways:

- **Show-through:** CG visible on the performer, where the ZED's depth wrongly says "far".
- **Halos and false cut-outs:** holes cut into CG around the performer, where unreliable pixels wrongly say "near". These concentrate along silhouettes, where the stereo matching cannot tell foreground from background.

### The live pipeline (summary)

| Stage | Where it runs | What it does |
|---|---|---|
| Confidence gate | Jetson, `zed_ndi_streamer.py` | Removes depth pixels whose ZED confidence value is above the threshold and sends them as an explicit "invalid" code. The threshold is 95, the SDK default, so the gate is almost open |
| Depth transport | Jetson → NDI → Unreal Engine | Depth encoded as 8-bit codes (0–235 = 0.5–6.0 m, 255 = invalid), one step is 2.3 cm. Each frame carries its capture time |
| Depth selection | Unreal Engine, `PlateSync` component | Picks the depth frame captured closest to the moment of the plate |
| Cleaning | Unreal Engine, `M_ZED_DepthClean` | Before the projection: a pixel at an outline takes the average depth of the side it belongs to, small steps are smoothed and small holes are filled |
| Reprojection | Unreal Engine, `M_ZED_DepthReproject` | Moves the depth into the plate camera's viewpoint with the Phase 3 calibration, by walking along each plate pixel's line of sight through the depth map. Includes the lens distortion and the camera movement between the depth frame and the plate |
| Median filter | Unreal Engine, `M_ZED_DepthMedian` | 5 × 5 median and an average of similar neighbours: remove what is left of isolated errors |
| Occlusion matte | Unreal Engine, `M_MatteEMA` | Compares real and virtual depth, with a soft transition of about 2 cm. The name dates from a temporal average that is no longer used |
| Edge refinement | Unreal Engine, `M_DepthOcclusionComposite` | Guided filter that moves the matte edge to the edge visible in the plate (radius 12 px, ε 0.0003), feather 1 px, sharpening 0.5 |

Findings from bringing this pipeline up on the rig:

- **The NDI depth texture is treated as a colour image.** Unreal Engine marks NDI video textures as sRGB and converts every value with the sRGB-to-linear curve when it reads them. For depth codes this compresses all distances towards the camera (2.0 m was read as about 0.8 m), so the reprojection over-corrected the parallax between the two cameras. The shader now converts the values back.
- **Cleaning has to come before the projection.** Around every object the depth map has a thin border of missing and false values. The projection stretches this border into spikes, which no later filter removes completely. A hole-fill stage after the projection made the edges worse and was removed.
- **A stronger confidence gate did not help.** With a threshold of 50, CG cut into the performer's body. The gate was therefore opened to 95, and the edge is corrected by the cleaning and the guided filter instead.
- **Temporal smoothing was removed.** It compares a pixel with its own past and trailed behind movement.

### 6.1 The offline service: confidence-gating validation

```bash
docker compose run --rm occlusion ./run_occlusion.sh <dataset name> [options]
```

The ZED SDK gives every depth pixel a **confidence value** from 1 (reliable) to 100 (unreliable). The gate removes every pixel above a threshold. This service measures, on a recorded dataset, **how many pixels the gate removes, where, and how that changes with scene motion**, before a threshold is used live. It reads the synced `zed_depth` and `zed_confidence` frames, so it runs after Phases 1 and 2.

| Option | Default | Meaning |
|---|---|---|
| `--confidence-threshold` | 50 | Pixels with a confidence value above this are removed (lower value = more reliable pixel) |
| `--trim-start` | 1000 | Frames excluded from the start of the dataset |
| `--trim-end` | 1000 | Frames excluded from the end of the dataset |
| `--sample-count` | 12 | Number of sample frames, chosen to span slow to fast scene motion |
| `--frames` | none | Extra frame indices to include as samples |

The first and last frames of a recording show the performer walking to and from the cameras, so they are excluded from every statistic, plot and sample.

**What it computes**

- **Removal rate** per frame: pixels removed by the gate ÷ pixels that have a depth value. Pixels without depth are left out, because the gate cannot remove what is already missing.
- **Scene motion** per frame: the average depth change, in millimetres, against the frame 5 frames earlier. It shows whether removal follows movement, and it chooses sample frames from slow to fast movement.
- **Removal frequency** per pixel: in how many of the analysed frames each pixel was removed. It separates persistent removals (static scene edges) from removals that move with the performer.

### Result — dataset_01 (threshold 50, frames 400 to 6049)

| Statistic | Value |
|---|---|
| Mean share of valid pixels removed | 0.64 % |
| Median | 0.54 % |
| Maximum | 1.93 % (frame 1111) |
| Empty-room baseline (static furniture edges) | about 0.42 % |

| Frames | Mean removed | Note |
|---|---|---|
| 400 to 949 | 0.54 % | |
| 950 to 1881 | 0.99 % | Performer moves closer to and further from the camera |
| 1882 to 2300 | 0.49 % | |
| 2300 to 3000 | 0.65 % | |
| 3000 to 4700 | 0.59 % | |
| 4700 to 6049 | 0.52 % | |

The removed pixels concentrate on silhouette edges, in the gaps between the arms and the torso, and in a few regions on the body that repeat at the same locations over time. On the live rig, the same threshold raises the share of pixels without depth from about 6 % (SDK default threshold 95) to 10–12 %, and removes false "near" pixels that cut holes into the CG. It also removed pixels on the body, so the live system now uses 95 (see the summary above).

### Plots

**Removal rate and scene motion** — `occlusion/confidence_gating_rejection_rate.png`

![Confidence gating rejection rate](docs/assets/occlusion/confidence_gating_rejection_rate.png)

> Top: the share of depth pixels the gate removed in each frame; the dashed line is the mean. Bottom: how much the scene moved in each frame. The numbered dotted lines mark the frames shown as sample figures. When the removal rate rises together with the motion, the gate is reacting to the performer (moving silhouettes, motion blur) rather than to the static room.

**Where pixels are removed** — `occlusion/rejection_frequency_map.png`

![Rejection frequency map](docs/assets/occlusion/rejection_frequency_map.png)

> Every pixel coloured by the share of analysed frames in which it was removed. Dark red lines (close to 100 %) are static edges of the room and furniture, removed in nearly every frame. Faint, spread areas are removed only some of the time, where the performer moved. The colour scale is stretched (square root) so that rare removals stay visible.

**Sample frame** — `occlusion/samples/sample_NN_frame_<index>.png`

![Occlusion sample frame](docs/assets/occlusion/sample_example.png)

> One analysed frame in three panels. 1: the depth map (distance of every pixel). 2: the confidence map (the sensor's own reliability score). 3: the result of the gate, with removed pixels in red. The bottom row zooms 4× into the region where the most pixels changed in this frame, ignoring static edges. The title gives the share of pixels removed in this frame.

**Output: `occlusion_stage1_report.json`**

```json
{
  "meta": {
    "dataset": "dataset_01",
    "stage": "confidence_gating",
    "confidence_threshold": 50,
    "analysed_range": { "first_frame": 400, "last_frame": 6049, "trim_start": 400, "trim_end": 942 }
  },
  "summary": {
    "mean_pct_rejected_of_previously_valid_pixels": 0.636,
    "median_pct_rejected_of_previously_valid_pixels": 0.543,
    "max_pct_rejected_of_previously_valid_pixels": 1.929,
    "frame_with_max_rejection": 1111
  },
  "samples": [
    { "sample": 1, "frame_idx": "...", "reason": "...", "file": "sample_01_frame_<index>.png" }
  ],
  "per_frame": [
    {
      "frame_idx": "...",
      "n_valid_depth_pixels": "...",
      "n_removed_pixels": "...",
      "pct_rejected_of_previously_valid_pixels": "...",
      "motion_energy_mm": "..."
    }
  ]
}
```

> The `summary` values are those of the dataset_01 run; the `samples` and `per_frame` entries show the field layout only. `motion_energy_mm` is `null` for the first frames of the range, where there is no earlier frame to compare against.

### 6.2 The edge test

```bash
docker compose run --rm occlusion ./run_occlusion.sh --edge <run> [options]
```

The live occlusion cleans the depth map before it is projected into the plate camera, and fits the edge to the plate image afterwards. This test repeats these steps on one recorded scene and measures the cut-out after each of them against the outline of the object in the plate.

Two files in `data/raw/edge/<run>/` are needed, taken while the rig and the scene stand still:

- `snapshot.npz`: `curl "http://<rig>:2002/snapshot?frames=10" -o snapshot.npz`
- `plate.png`: the plate image without CG. Borders of a screenshot are cut with `--trim`.

| Value | Meaning |
|---|---|
| offset | Mean distance of the cut-out from the object; positive means too large |
| 95 % | 95 % of the outline is closer than this |
| roughness | Unevenness of the outline |
| flicker | Share of pixels near the edge that change sides between two depth frames, although nothing moves |

Use an object that stands out from its background, and limit the test to it with `--region`. The background around it has to be plain: in front of a pattern, dark parts of the pattern are taken for the object. Check `reference.jpg` first: the green line has to follow the object. The guided filter uses the same plate image as the reference, so its value is slightly favoured. The live result is measured with the [occlusion test](#73-occlusion-test).

### Result — edge test `jacket`

The sleeve of a dark jacket on a stand, in front of a dark background, with a virtual surface at 3.5 m:

```bash
docker compose run --rm occlusion ./run_occlusion.sh --edge jacket --region 1230 570 1790 800 --trim 1 9 1 4
```

| Step | Offset | 95 % | Roughness | Flicker |
|---|---|---|---|---|
| Projected without cleaning | 1.9 px | 11.7 px | 3.2 px | 2.8 % |
| Cleaned before the projection | 1.2 px | 6.0 px | 1.9 px | 1.0 % |
| With guided filter | −0.2 px | **3.2 px** | 1.5 px | 0.4 % |

![Edge of the sleeve after each step](docs/assets/occlusion/edge_steps.png)

> The sleeve in front of the virtual surface (blue) after each step, brightened for display. Dark areas outside the sleeve are real background that should be covered. Top: the spikes the projection makes out of the border of the depth map. Middle: cleaning first removes the spikes, but the cut-out stays slightly too large. Bottom: the guided filter moves the edge onto the sleeve.

This is one object at rest. The rest of the jacket hangs in front of a checkerboard and is left out, because its outline cannot be found reliably there.

### 6.3 Limits

- The removal rate is a **proxy**: it shows that the gate targets the right pixels, not how often the live composite is actually wrong, which needs the live system.
- The edge refinement runs live only in Unreal Engine. The edge test repeats its steps on one scene at rest; movement is measured on the rig.
- **Disocclusion:** next to every foreground object there is a strip the plate camera sees and the ZED cannot (about 13 cm between the two optical centres on the dataset_05 rig, about 9 cm on the dataset_06 rig). The reprojection fills it with the background depth, which is correct for the background but cannot recover detail inside the strip.

---

## 📏 Phase 7: System Validation

```bash
docker compose run --rm validate ./run_validation.sh <run> [--calibration DATASET] [--set KEY=VALUE ...] [--skip-detection]
docker compose run --rm validate ./run_validation.sh <run> --occlusion [--set KEY=VALUE ...]
docker compose run --rm validate ./run_validation.sh --compare [run ...]
```

Phases 2 and 3 validate the calibration on recorded datasets. This phase measures the **complete live system**: camera tracking, network, smoothing, plate delay, CG cameras and composite together, from a recording of the final image. It replaces judging by eye with numbers that can be compared between runs, so the effect of a setting or a filter is measured by switching it on and off.

### 7.1 How it works

The recording shows two objects side by side, at the same distance from the camera:

- the **real ChArUco board** of Phase 3 on a stand, which is part of the plate image, and
- a **virtual marker**: a flat plane in Unreal Engine with one ArUco marker as its texture (`DICT_4X4_50`, ID 49, not used by the board), which is part of the CG layer.

![Real board and virtual marker in the composite](docs/assets/validation/composite_frame.jpg)

> One frame of the composite with the detections drawn on it. Orange: the real board. Blue: the virtual marker, which exists only in Unreal Engine.

The board shows the true camera motion in every frame. From it, the service computes where the virtual marker should appear and compares that with where it does appear. The difference is the error of the whole system. Both objects are measured in the **same frame**, so an uneven or shaky pan moves both together and does not create an error by itself.

The marker's place next to the board is taken from the first still period of the recording. A constant placement offset is therefore not counted as an error: every result is a change relative to that period.

| Step | Script | Question it answers |
|---|---|---|
| 1 | `detect_markers.py` | Where are the board and the marker in every frame, and where should the marker be? |
| 2 | `analyse_stillness.py` | How much does the marker tremble while the camera is still? |
| 3 | `analyse_delay.py` | How late is the CG layer, and does the tracking get lost? |
| 4 | `analyse_lens.py` | How does the error change across the image, and how much of it is lens distortion? |
| 5 | `compare_runs.py` | What changed between runs? |
| Occlusion test | `analyse_occlusion.py` | How late is the depth, and how clean is the edge of the cut-out? (7.3) |

### 7.2 Recording a run

1. Place the board facing the camera at lens height, about 1.5 m away. Do not put it on a screen.
2. Place the virtual plane at the same distance as the board, beside it. A plane at another distance shifts against the board during a pan even with perfect tracking.
3. Use a short exposure time (about 1/500 s). Motion blur hides the small markers of the board.
4. Record the final composite at 1920 × 1080 and a constant 30 fps, for example the NDI output in OBS, without scaling.
5. Start with at least 5 seconds of standing still, then pan slowly. For the lens error, also hold still for a few seconds with the marker near the centre, halfway to the edge and at the edge, and return to the start.
6. Save it as `data/raw/validation/<run>.mp4` (or `.mkv`).

Change **one setting at a time** between runs, keep the pan speeds similar, and store the settings with the run:

```bash
docker compose run --rm validate ./run_validation.sh test_03_edges \
    --set smoothing=off --set plate_delay_ms=160 --set lens_correction=on
```

`lens_correction` also changes the calculation. With `on`, the marker is compared with its position in the distorted image, because the CG layer then contains the distortion of the plate lens. Without it, the CG layer is treated as an ideal pinhole image. The other settings are only stored.

`--calibration` names the dataset whose spatial calibration describes the plate lens (default `dataset_06`). `--skip-detection` reuses the detections and repeats only the analysis.

### 7.3 Occlusion test

This test uses its own recording: a person walks between the camera and a **plain, coloured CG plane**. No board or marker is needed. The occlusion cuts a hole into the plane where the ZED sees the person. When the hole does not match the person, the real background becomes visible as a **strip** between the plane and the person.

- **Strip while standing still:** the edge error of the cut-out.
- **Roughness and boiling while standing still:** how jagged the edge is, and how much it changes between two video frames. For both, 95 % of the rows are below the reported value.
- **Strip while walking:** the same as standing, plus the distance walked during the delay between the depth and the camera image. The delay is the extra width divided by the walking speed in the image.

Recording: the camera stays on the tripod, the first second shows the scene without the person, and the person wears dark clothes in front of a light, colourless pattern that extends above the plane. Walk in both directions, slowly and at normal speed, and stand still in front of the plane for at least two seconds.

### 7.4 Acceptance limits

| Quantity | Limit | Reason |
|---|---|---|
| Trembling while still | 0.5 px | Hard to see at 1080p |
| Delay of the CG layer | 5 ms | About 2 px of error in a slow pan (10°/s) and 5 px in a fast one (30°/s) |
| Error across the image, camera still | 2 px | The calibration itself is accurate to about 1.2 px (3.7) |
| Depth delay of the occlusion | 17 ms | Half a frame: the best that choosing the nearest depth frame can reach at 30 fps |
| Background strip, person still | 5 px | Provisional, set before the first measurement |

These are engineering targets of this project, not a published standard. They are defined in one place, `LIMITS` in `system_validation/validation_common.py`. A result is **borderline** when its uncertainty reaches across the limit.

### 7.5 Results

The baseline shows the system before the corrections, the later runs show it after them. `runs.csv` in `docs/assets/validation/` holds the values of all runs.

#### Baseline, 27 and 28 December 2026

ZED SDK 5.2, plate delay 1 frame, pinhole CG cameras (no lens distortion). *Smoothing* is the 1 Euro Filter on the camera pose with `FcMin` 0.5, `Beta` 0.05, `DCutoff` 1.0 on all axes; *offset* is the LiveLink source offset.

| Run | Offset | Smoothing | Delay | Typical error while panning | Trembling | Lost tracking |
|---|---|---|---|---|---|---|
| `trial1_offset33_smoothing-on` | 33 ms | on | 185 ± 22 ms | 19.8 px | 0.03 px | 1.4 s |
| `trial2_offset0_smoothing-on` | 0 | on | 150 ± 41 ms | 17.9 px | 0.03 px | 3.3 s |
| `trial3_offset0_smoothing-off` | 0 | off | **5 ± 14 ms** | **4.2 px** | 0.04 px | none |
| `test_03_edges` | 0 | off | 10 ± 11 ms | 1.2 px | 0.01 px | none |

- **The smoothing filter causes most of the delay.** With these values it adds about 145 ms and removes almost no visible trembling on a tripod.
- **The method measures a known change correctly.** Between the first two runs only the LiveLink offset changed, by 33 ms; the measured delay changed by 35 ms.
- **Lost tracking** occurred once in each run with smoothing on and in neither run with it off. Four runs are not enough to name the cause.

Error with the camera still, `test_03_edges`:

| Marker position (from the optical centre) | Visible error | Left after removing lens distortion |
|---|---|---|
| +353 px (start) | 0 (reference) | 0 (reference) |
| +604 px (halfway) | 12.0 px | 3.7 px |
| +851 px (edge) | **18.3 px** | 2.0 px |
| +381 px (returned to the start) | 6.2 px | **5.6 px** |

- **Lens distortion is the largest error.** At the edge, correcting it would reduce the error from 18.3 px to about 2 px. This confirms, in the live image, the distortion that Phase 3 predicts for the pinhole runtime.
- **The tracking drifts.** After the camera returned to its starting position the marker was 5.6 px off, and it kept moving slowly while the camera stood still. Neither smoothing nor a lens correction removes this.

Occlusion, `test_04_walkPast` (13 walks past the camera):

| Quantity | Result | Limit |
|---|---|---|
| Background strip, person still | 3 px | 5 px: pass |
| Depth delay, typical walk | 7 ms | |
| Depth delay, high end (90th percentile of the walks) | **29 ms** | 17 ms: fail |
| Widest strip | **86 px** | |

- **The edge is good when the person stands still.** The remaining error is timing.
- **The depth delay is not constant.** It varies between walks from 0 to about one frame (33 ms). A fixed plate delay cannot correct a changing delay; the depth frame has to be chosen by its capture time.
- **Walks to the right show more delay than walks to the left.** A pure delay would be equal in both directions, so part of the error may depend on the side of the person. The cause is not known yet.
- **The widest strip is a short stall:** for a few frames the depth was about three frames late.

#### After the corrections, 30 December 2026

The CG layer and the depth are now chosen by capture time, the lens distortion is corrected, and the rig is connected by cable. Smoothing is off in all runs of this table.

| Run | Change | Delay | Typical error while panning | Error after returning to the start |
|---|---|---|---|---|
| `test_03_switchDelay` | Before the corrections of the delay | 83 ± 23 ms | 6.7 px | 19.2 px |
| `fix_test` | Hidden delay in Live Link cancelled | 5 ± 15 ms | 3.2 px | 2.7 px |
| `change_ZED_settings` | Other tracking settings of the ZED | **3 ± 9 ms** | 2.7 px | 0.5 px |
| `acitvate_interpolation` | Interpolation between two poses | 15 ± 9 ms | 1.9 px | 0.8 px |

- **The hidden delay came from Live Link.** It estimates the travel time of the poses and subtracts it. The poses already carry their capture time, so the travel time was subtracted twice.
- **The lens correction works at the right edge.** In `test_03_edges_wired_setUp`, the marker was 3.7 px off at 856 px from the centre, compared with 18.3 px at almost the same place before. This is still above the limit of 2 px.
- **Left of the centre, 8 to 10 px remain** in the later runs, even with a still camera. The cause is not known.

Occlusion, `G_1` (34 walks), recorded before the guided filter was widened to 12 px:

| Quantity | Result | Limit |
|---|---|---|
| Background strip, person still | 7 px left, 5 px right | 5 px: fail |
| Roughness and boiling, person still | 1 px and 1 px | |
| Depth delay, typical walk | **0 ms** | |
| Depth delay, high end | 30 ms | 17 ms: fail |
| Widest strip | 85 px, between arm and torso | |

- **The depth fits the plate in time.** In the 22 walks of at least 10 px per frame, the delay lies between −6 and 0 ms. All high values belong to slower movements, where a small edge error is divided by a low speed and looks like a delay.
- **The strip is wider than in the baseline**, but the two tests used planes of different size and are only roughly comparable.

#### Smoothing with the One Euro Filter, 31 December 2026

`Beta` is now 5 instead of 0.05 (`FcMin` 0.5 and `DCutoff` 1.0 are unchanged). Both runs contain still periods, slow and fast pans, tilts and handheld movement.

| Run | Smoothing | Delay | Trembling |
|---|---|---|---|
| `test_05_smoothing_off` | off | 20 ± 7 ms | 0.043 px |
| `test_05_smoothing_on` | on | 15 ± 10 ms | 0.033 px |

- **The filter adds no measurable delay.** The difference between the runs is smaller than their uncertainty. With the old `Beta` it was about 145 ms. The filter itself is measured from the engine log in [`XR_System_Tracking`](https://github.com/Muhannad7794/XR_System_Tracking).
- **The delay is above the limit in both runs**, so its cause is not the filter. These runs also contain faster movement than the earlier ones.
- **Tilting makes the tracking drift.** In the still period after the tilts, the marker was 33 to 37 px too low in both runs, and during the handheld part the error grew to almost 100 px. The board and the marker are filmed together, so this is an error of the tracked pose and not a movement of the tripod. Smoothing cannot correct it.
- **The drift limits the comparison.** Periods with a large error are left out of the delay. In the run without smoothing this is most of the recording, so its value describes mainly the first pans.
- **13 % of the frames of the run with smoothing are repeated.** They are left out of the calculation.

### 7.6 Plots

**Comparison of runs** — `validation/comparison.png`

![Comparison of validation runs](docs/assets/validation/comparison.png)

> Selected runs, with the limit as a dashed line. Bars that end left of the line pass. Each panel lists only the runs in which that quantity was measured. `test_03_edges_wired_setUp` was recorded before the hidden delay was found, which explains its long delay.

**Error over time** — `validation/<run>/delay_over_time.png`

| Smoothing on | Smoothing off |
|:---:|:---:|
| ![Error over time, smoothing on](docs/assets/validation/delay_over_time_smoothing_on.png) | ![Error over time, smoothing off](docs/assets/validation/delay_over_time_smoothing_off.png) |

> Top: the horizontal position of the marker (blue) and where it should be (orange). Bottom: the difference. With a delay the blue curve runs behind the orange one, and the error changes sign with the pan direction. Grey areas are periods of lost tracking, which are left out of the delay estimate. The two plots have different vertical scales.

**Error against pan speed** — `validation/<run>/delay_against_speed.png`

| Smoothing on | Smoothing off |
|:---:|:---:|
| ![Error against speed, smoothing on](docs/assets/validation/delay_against_speed_smoothing_on.png) | ![Error against speed, smoothing off](docs/assets/validation/delay_against_speed_smoothing_off.png) |

> Each dot is one video frame. A pure delay places the dots along a sloped line: the faster the pan, the larger the error, and the slope is the delay. Dots spread around a nearly flat line mean that the remaining error is not a delay.

**Error across the image** — `validation/<run>/lens_error.png`

![Error across the image](docs/assets/validation/lens_error.png)

> The error in each still period against the marker's position in the image, before the lens correction. Blue: what the viewer sees. Orange: what would remain after a perfect distortion correction. A blue series that grows towards the edge while the orange one stays low is lens distortion. Orange points away from zero are tracking drift, placement or calibration error.

![Error across the image with the lens correction](docs/assets/validation/lens_error_corrected.png)

> The same test with the lens correction running. The orange series is left out, because the image shown to the viewer is already corrected.

**Occlusion delay** — `validation/<run>/occlusion_delay.png`

![Occlusion strip and depth delay](docs/assets/validation/occlusion_delay.png)

> `G_1`. Top: the width of the background strip in every frame against the walking speed. Dots along the bottom are frames in which the depth fits; dots near the orange line are one frame late, and dots above it are later still. Bottom: the median delay of each walk.

**Movement while still** — `validation/<run>/stillness.png`

![Movement while still](docs/assets/validation/stillness.png)

> The position of the virtual marker (blue) and the real board (orange) while the camera does not move. Fast movement is trembling. Slow movement is tracking drift, which smoothing does not remove.

### 7.7 Limits

- The service measures the **total** error. The share of one component is found by changing only that component between two runs.
- The delay of an adaptive filter depends on speed: the 1 Euro Filter delays slow movement more than fast movement. The value is an effective delay at the pan speed of the run, which is stored with it.
- The uncertainty of the delay is larger than its 5 ms limit in these runs, so values near the limit cannot be separated from it.
- The delay is measured from horizontal movement only. Tilts and forward movement are not included.
- Drift over time also contributes to the error between still periods.
- Repeated video frames are detected and left out. A dropped frame in the recording does not change the measured position error, but a pause in the video is not evidence of a tracking stall. Frame delivery of the ZED is tested on the Jetson with `diagnostics/grab_test.py` in the rig repository.
- The occlusion test sees only a strip that opens beside the person. On the other side the CG plane covers part of the person, which has the same cause but is not measured. Depth that arrives too early is not detected either.

---

## 🔗 Related Repositories

| Repository | Role |
|---|---|
| [`XR_System_Occlusion`](https://github.com/Muhannad7794/XR_System_Occlusion) | This repository. Offline pipeline: extraction, temporal and spatial alignment, kinematics, occlusion validation, system validation. |
| [`XR_System_runtime`](https://github.com/Muhannad7794/XR_System_runtime) | UE5 runtime: camera tracking, compositing, occlusion, EI descriptor components, Niagara, mode switching. |
| [`XR_System_Tracking`](https://github.com/Muhannad7794/XR_System_Tracking) | Analysis of the camera smoothing: One Euro Filter and three earlier models, with a runtime validation. |
| [`XR_System_rig`](https://github.com/Muhannad7794/XR_System_rig) | Software of the Jetson: tracking, depth stream, recorder, diagnostics. |

---

## Output Reference

| Path | Contents |
|---|---|
| **Extraction** | |
| `data/extracted/<dataset>/plate_rgb/` | Plate frames |
| `data/extracted/<dataset>/zed_rgb/` | Rectified ZED left images |
| `data/extracted/<dataset>/zed_depth/` | 16-bit ZED depth maps, millimetres, 0 = no depth |
| `data/extracted/<dataset>/zed_confidence/` | 8-bit ZED confidence maps, 1 (reliable) to 100 |
| `data/extracted/<dataset>/zed_frames.csv`, `plate_frames.csv` | Per-frame timestamps, luma and motion |
| `data/extracted/<dataset>/extraction_info.json` | Extraction summary and recorder-log comparison |
| `data/json_output/<dataset>/zed_intrinsics_extraction.json` | Rectified ZED intrinsics of the extraction session |
| **Temporal alignment** | |
| `data/json_output/<dataset>/frame_mapping.json` | Plate frame → ZED frame, active window |
| `data/json_output/<dataset>/frame_mapping_full.json` | The same for the whole overlap |
| `data/json_output/<dataset>/frame_mapping_detail.csv` | Times, matched frame, residual and flags per plate frame |
| `data/json_output/<dataset>/sync_report.json` | Offsets, cover events, drift check, decisions |
| `data/json_output/<dataset>/smoothed_frame_mapping.json` | Median-filtered mapping (the one compiled) |
| `data/txt_output/<dataset>/mapping_comparison.txt` | Frames changed by the smoothing |
| `data/plots/<dataset>/sync/` | `sync_luma.png`, `sync_correlation.png`, `sync_drift.png`, `sync_residuals.png` |
| `data/plots/<dataset>/drift_comparison.jpg` | Frame offset over the recording, raw and smoothed |
| `data/synced/<dataset>/` | `plate_rgb/`, `zed_rgb/`, `zed_depth/`, `zed_confidence/`, `synced_index.csv` |
| **Spatial alignment** | |
| `data/json_output/<dataset>/zed_intrinsics.json` | ZED rectified intrinsics used by the calibration |
| `data/json_output/<dataset>/detections.json.gz` | Board detections, usability and stillness for every frame |
| `data/json_output/<dataset>/detection_summary.json` | Detection counts |
| `data/json_output/<dataset>/plate_intrinsics.json` | Plate camera lens models, held-out errors, selected model |
| `data/json_output/<dataset>/pair_selection.json` | Calibration and held-out pairs with pose features |
| `data/json_output/<dataset>/spatial_calibration.json` | Extrinsics, uncertainty, Unreal Engine values, board used |
| `data/json_output/<dataset>/validation_report.json` | Held-out, distance-resolved and end-to-end errors, checks, grade |
| `data/picked_for_alignment/<dataset>/`, `data/picked_for_validation/<dataset>/` | Copies of the selected calibration and held-out frames |
| `data/plots/<dataset>/spatial/` | `detection_timeline.png`, `plate_intrinsics_models.png`, `plate_intrinsics_coverage.png`, `plate_runtime_displacement.png`, `pair_selection_features.png`, `reprojection_error_analysis.png`, `error_vs_distance.png`, `bias_vs_inverse_distance.png`, `depth_scale_check.png`, `error_across_plate_frame.png`, `corner_coverage_plate_rgb.png`, `corner_coverage_zed_rgb.png` |
| **Kinematics** | |
| `data/extracted/<dataset>/kinematics/raw_skeleton_data.csv` | Raw 38-joint 3D coordinates (mm) per tracked frame |
| `data/plots/<dataset>/kinematics/` | `1Euro_noise_reduction_{joint}_{axis}.png`, `lma_expansiveness.png` |
| **Occlusion refinement** | |
| `data/json_output/<dataset>/occlusion_stage1_report.json` | Gating statistics, per-frame rates, selected samples |
| `data/plots/<dataset>/occlusion/` | `confidence_gating_rejection_rate.png`, `rejection_frequency_map.png`, `samples/` |
| `data/raw/edge/<run>/` | `snapshot.npz` and `plate.png` of the edge test (input) |
| `data/json_output/edge/<run>/edge.json` | Values after each step, settings |
| `data/plots/edge/<run>/` | `edge_steps.png`, `reference.jpg` |
| **System validation** | |
| `data/raw/validation/<run>.mp4` | Recording of the final composite (input) |
| `data/json_output/validation/<run>/settings.json` | Runtime settings, video, board and still periods of the run |
| `data/json_output/validation/<run>/frames.csv` | Board, marker and target position in every frame |
| `data/json_output/validation/<run>/stillness.json`, `delay.json`, `lens.json`, `occlusion.json` | Results, limits and verdicts |
| `data/json_output/validation/runs.csv` | One row per run |
| `data/plots/validation/<run>/` | `composite_frame.jpg`, `stillness.png`, `delay_over_time.png`, `delay_against_speed.png`, `lens_error.png`, `occlusion_delay.png`, `occlusion_largest_strip.jpg` |
| `data/plots/validation/comparison.png` | The compared runs |

### README figures

`data/` is not tracked by Git, so the figures shown above are copies in `docs/assets/`. After a new run, refresh them with:

```bash
./collect_readme_assets.sh [spatial and temporal dataset] [kinematics dataset] [occlusion dataset]
# default: ./collect_readme_assets.sh dataset_06 dataset_01 dataset_01
```

The validation figures are refreshed separately, because they come from several runs:

```bash
./collect_readme_assets.sh --validation [run with smoothing on] [run with smoothing off] [run with holds] [the same with lens correction] [occlusion run]
# default: --validation trial2_offset0_smoothing-on trial3_offset0_smoothing-off test_03_edges test_03_edges_wired_setUp G_1

./collect_readme_assets.sh --edge [run]
# default: --edge jacket
```

This also copies `runs.csv` to `docs/assets/validation/`, so the numbers behind the figures are under version control.

---

## Directory Structure

See [`directory_structure.txt`](directory_structure.txt) for the annotated tree. In short:

```
XR_System_Occlusion/
├── data/                     # Not tracked: raw recordings and every output
├── docs/                     # Project page and the README figures (docs/assets/)
├── temporal_alignment/       # Phase 2 (and check_svo.py)
├── spatial_alignment/        # Phase 3
├── skeleton_filtering/       # Phase 4
├── occlusion_refinement/     # Phase 6
├── system_validation/        # Phase 7
├── extract_frames.py         # Phase 1
├── run_extract.sh  run_temporal.sh  run_spatial.sh  run_filtering.sh  run_occlusion.sh
├── run_validation.sh
├── collect_readme_assets.sh
├── docker-compose.yml  Dockerfile  requirements.txt
└── README.md  directory_structure.txt
```