#!/usr/bin/env bash
set -euo pipefail

# Builds an offline-installable bundle of Eclipse for a Windows target with no
# internet access. Run this on a machine WITH internet (this one) -- it does NOT
# need to be Windows itself; pip can fetch win_amd64 wheels cross-platform as long
# as PyPI publishes prebuilt wheels for that platform (it does, for everything in
# requirements.txt). Produces a single zip to carry into the air-gapped environment.
#
# Usage: ./scripts/build_offline_bundle.sh [python-version-tag]
#   e.g.: ./scripts/build_offline_bundle.sh 311        (default -- Python 3.11)
#         ./scripts/build_offline_bundle.sh 312

PY_TAG="${1:-311}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="$HERE/dist"
BUNDLE_NAME="eclipse-offline-win_amd64-cp${PY_TAG}"
WORK_DIR="$OUT_DIR/$BUNDLE_NAME"

echo "Building offline bundle for Windows (win_amd64, cp${PY_TAG})..."
rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR/wheelhouse"

pip download \
  --platform win_amd64 \
  --python-version "$PY_TAG" \
  --implementation cp \
  --abi "cp${PY_TAG}" \
  --only-binary=:all: \
  -d "$WORK_DIR/wheelhouse" \
  -r "$HERE/requirements.txt" \
  -r "$HERE/requirements-windows.txt"

echo "Copying application files..."
rsync -a "$HERE"/ "$WORK_DIR/app/" \
  --exclude venv \
  --exclude __pycache__ \
  --exclude '*.pyc' \
  --exclude .pytest_cache \
  --exclude .git \
  --exclude .pytest_cache \
  --exclude dist \
  --exclude connections.json \
  --exclude users.json \
  --exclude schedules.json \
  --exclude incremental_state.json \
  --exclude logs \
  --exclude scripts

cp "$HERE/requirements.txt" "$WORK_DIR/"
cp "$HERE/requirements-windows.txt" "$WORK_DIR/"

cat > "$WORK_DIR/INSTALL_WINDOWS.txt" <<EOF
Eclipse -- offline install as a Windows Service (air-gapped)
==============================================================

This installs Eclipse as a background Windows Service on ONE shared machine that your
team reaches over the browser -- it is not meant to be installed per-person. It starts
on boot, keeps running after you log out, and restarts itself if it crashes (once you
set the recovery options in step 8).

Prerequisite: Python 3.${PY_TAG#3} (64-bit) already installed on this machine.
Check with:  py -3.${PY_TAG#3} --version

1. Copy this whole folder onto the target machine (USB, internal file share, etc).
2. Open an *elevated* (Run as Administrator) Command Prompt or PowerShell in this folder.
3. Create a virtual environment:
     py -3.${PY_TAG#3} -m venv app\venv
4. Activate it:
     app\venv\Scripts\activate
5. Install dependencies from the bundled wheels (no internet needed):
     pip install --no-index --find-links=wheelhouse -r requirements.txt
     pip install --no-index --find-links=wheelhouse -r requirements-windows.txt
6. Register pywin32's service hooks (one-time, only needed if step 5 didn't already
   run it automatically -- if "python windows_service.py debug" in step 9 works,
   skip this):
     python app\venv\Scripts\pywin32_postinstall.py -install
7. Set the environment variables the service will run with. These must be *System*
   variables (Windows Services don't see a logged-in user's own env vars) -- set via
   System Properties > Environment Variables > System variables, or from an elevated
   prompt with /M:
     setx /M VAULT_ADDR "https://your-internal-vault:8200"
     setx /M VAULT_TOKEN "your-token-here"
     setx /M MASKFORGE_USERNAME "your-chosen-admin-username"
     setx /M MASKFORGE_PASSWORD "your-chosen-admin-password"
   Optional, to change the default bind address/port (default: all interfaces, 5050):
     setx /M ECLIPSE_HOST "0.0.0.0"
     setx /M ECLIPSE_PORT "5050"
   Close and reopen your elevated prompt after "setx" so the new values take effect.
8. Install and start the service:
     cd app
     python windows_service.py install
     python windows_service.py start
   Configure it to restart automatically on crash (Services app > Eclipse > Recovery
   tab > "Restart the Service" for first/second/subsequent failures), or via:
     sc failure Eclipse reset= 86400 actions= restart/60000/restart/60000/restart/60000
9. To test without registering a service first (runs in the foreground, Ctrl+C to stop):
     python windows_service.py debug
10. From any machine on your network, open http://<this-machine-hostname>:5050

To stop/remove later:
     python windows_service.py stop
     python windows_service.py remove

IMPORTANT: this does not set up HTTPS. Login credentials and PHI sample previews
travel in plaintext unless you put a reverse proxy (IIS, nginx, an internal load
balancer) with TLS in front of port 5050 -- do that before pointing real users at
this over anything but localhost on a single trusted machine.
EOF

cd "$OUT_DIR"
rm -f "$BUNDLE_NAME.zip"
zip -rq "$BUNDLE_NAME.zip" "$BUNDLE_NAME"

echo ""
echo "Done: $OUT_DIR/$BUNDLE_NAME.zip"
echo ""
du -sh "$WORK_DIR/wheelhouse" "$WORK_DIR/app" "$OUT_DIR/$BUNDLE_NAME.zip" 2>/dev/null
echo ""
echo "Carry $BUNDLE_NAME.zip into the air-gapped environment and follow INSTALL_WINDOWS.txt inside it."
