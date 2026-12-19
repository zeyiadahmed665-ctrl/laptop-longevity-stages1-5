#!/bin/sh
# Laptop Longevity Local Agent installer (macOS). You run this yourself.
# No administrator needed: installs only inside your home folder.
# Needs: full_scanner.py in the same folder as this installer, python3.
# NOTE: not yet verified on a real Mac.
set -e
cd "$(dirname "$0")"
if [ ! -f full_scanner.py ]; then
  echo "full_scanner.py not found next to this installer."
  echo "Download it from the website into the same folder, then run this again."
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found, so the agent cannot start."
  echo "Install it from https://www.python.org/downloads/ then run this again."
  echo "Nothing was installed, scanned or uploaded."
  exit 1
fi
INSTALL_DIR="$HOME/Library/Application Support/LaptopLongevityAgent"
mkdir -p "$INSTALL_DIR"
cp full_scanner.py "$INSTALL_DIR/full_scanner.py"
cat > "$INSTALL_DIR/start-agent.command" <<'EOF'
#!/bin/sh
# Start the Laptop Longevity Local Agent (127.0.0.1 only, pairing token).
cd "$(dirname "$0")"
exec python3 full_scanner.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-agent.command"
if [ -d "$HOME/Desktop" ]; then
  cp "$INSTALL_DIR/start-agent.command" "$HOME/Desktop/Laptop Longevity Agent.command"
  chmod +x "$HOME/Desktop/Laptop Longevity Agent.command"
  echo "A start shortcut was placed on your Desktop: Laptop Longevity Agent.command"
fi
echo "Installed to: $INSTALL_DIR"
echo "Start it any time by double-clicking the Desktop shortcut"
echo "or: $INSTALL_DIR/start-agent.command"
echo "It prints a pairing token: paste that token into the website."
printf "Start the agent now? [y/N] "
read -r answer || answer=""
case "$answer" in
  y|Y|yes|YES) exec "$INSTALL_DIR/start-agent.command" ;;
  *) echo "Not started. Nothing was scanned or uploaded." ;;
esac
