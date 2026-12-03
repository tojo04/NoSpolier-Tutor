#!/usr/bin/env bash
# Creates .venv with a Python new enough for the latest boto3 (harness APIs).
set -e
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v $c >/dev/null 2>&1; then PY=$c; break; fi
done
ver=$($PY -c 'import sys;print("%d%02d"%sys.version_info[:2])')
if [ "$ver" -lt 310 ] && command -v dnf >/dev/null 2>&1; then
  echo "Python too old ($PY); installing python3.12 via dnf..."
  sudo dnf install -y python3.12 >/dev/null && PY=python3.12
fi
echo "Using $($PY --version)"
$PY -m venv .venv
. .venv/bin/activate
pip install -q -U pip
pip install -q -r requirements.txt
python -c "import boto3; c=boto3.client('bedrock-agentcore-control', region_name='us-east-1'); assert hasattr(c,'create_harness'), 'boto3 too old'; print('boto3', boto3.__version__, 'OK - harness APIs available')"
echo; echo "Now run:  source .venv/bin/activate && python deploy.py --dry-run && python deploy.py"
