#!/bin/bash

# Ensure the user provided a dataset argument
if [ -z "$1" ]; then
  echo "Usage: ./run_occlusion.sh <dataset_name> [--confidence-threshold N] [--sample-count N]"
  echo "Example: ./run_occlusion.sh dataset_01"
  echo ""
  echo "Edge test: ./run_occlusion.sh --edge <run> [--calibration dataset_06] [--cg-depth 3.5]"
  echo "           [--region X0 Y0 X1 Y1] [--trim LEFT TOP RIGHT BOTTOM] [--frames 4]"
  exit 1
fi

if [ "$1" = "--edge" ]; then
  RUN=$2
  shift 2
  echo "Occlusion edge test: $RUN"
  exec python3 occlusion_refinement/validate_edge.py --run "$RUN" "$@"
fi

DATASET=$1
shift
echo "===================================================="
echo "Starting Occlusion Refinement Validation for dataset: $DATASET"
echo "===================================================="

python3 occlusion_refinement/validate_occlusion.py --dataset "$DATASET" "$@"

echo "===================================================="
echo "Occlusion Refinement Validation Complete for $DATASET"
echo "Outputs saved to data/plots/$DATASET/occlusion/ and data/json_output/$DATASET/"
echo "===================================================="