#!/bin/sh
# Manual Instagram login in the outreach browser profile, shown over noVNC.
# The port is published on the VPS's 127.0.0.1 only; reach it through an SSH tunnel.
set -e
PASS=$(python -c "import secrets; print(secrets.token_urlsafe(9))")
Xvfb :99 -screen 0 1280x900x24 >/dev/null 2>&1 &
export DISPLAY=:99
sleep 1
x11vnc -display :99 -localhost -forever -quiet -passwd "$PASS" >/dev/null 2>&1 &
websockify --web /usr/share/novnc 6080 localhost:5900 >/dev/null 2>&1 &
echo "Open http://localhost:6080/vnc.html (through the SSH tunnel). Screen password: $PASS"
echo "Log in to Instagram there (password, 2FA, any CAPTCHA). It finishes by itself once you are in; up to 15 minutes."
exec python -m outreach.run login
