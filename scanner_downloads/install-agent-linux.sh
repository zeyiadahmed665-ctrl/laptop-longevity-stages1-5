#!/bin/sh
# Laptop Longevity Local Agent installer (Linux). You run this yourself.
# No administrator/sudo needed: installs only inside your home folder.
# Needs: full_scanner.py in the same folder as this installer, python3.
set -e
cd "$(dirname "$0")"
if [ ! -f full_scanner.py ]; then
  echo "full_scanner.py not found next to this installer."
  echo "Download it from the website into the same folder, then run this again."
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found, so the agent cannot start."
  echo "Install it with your package manager (e.g. sudo apt install python3), then run this again."
  echo "Nothing was installed, scanned or uploaded."
  exit 1
fi
INSTALL_DIR="$HOME/.local/share/laptop-longevity-agent"
mkdir -p "$INSTALL_DIR" "$HOME/.local/share/applications"
cp full_scanner.py "$INSTALL_DIR/full_scanner.py"
cat > "$INSTALL_DIR/start-agent.sh" <<'EOF'
#!/bin/sh
# Start the Laptop Longevity Local Agent (127.0.0.1 only, pairing token).
cd "$(dirname "$0")"
exec python3 full_scanner.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-agent.sh"
cat > "$HOME/.local/share/applications/laptop-longevity-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Laptop Longevity Agent
Comment=Local hardware diagnostics agent (127.0.0.1 only)
Exec=$INSTALL_DIR/start-agent.sh
Terminal=true
Categories=Utility;
EOF
echo "Installed to: $INSTALL_DIR"
echo "Start it any time from your apps menu (Laptop Longevity Agent)"
echo "or by running: $INSTALL_DIR/start-agent.sh"
echo "It prints a pairing token: paste that token into the website."
printf "Start the agent now? [y/N] "
read -r answer || answer=""
case "$answer" in
  y|Y|yes|YES) exec "$INSTALL_DIR/start-agent.sh" ;;
  *) echo "Not started. Nothing was scanned or uploaded." ;;
esac
