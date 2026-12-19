#!/usr/bin/env python3
"""Generate single-file installers embedding full_scanner.py (base64).

One download per OS, double-click, no terminal, no second file:
installs per-user (no admin), registers laptop-longevity:// protocol
handler + start shortcut, then launches the agent which opens the
website auto-paired. Run after changing full_scanner.py; a test
asserts the embedded payload matches the scanner byte for byte.
"""
import base64, io, pathlib, textwrap, zipfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
scanner = (ROOT / "scanner_downloads/full_scanner.py").read_bytes()
b64 = base64.b64encode(scanner).decode()
lines = textwrap.wrap(b64, 76)
quoted = "".join(f'"{l}"\n' for l in lines)

# Full local app payload: backend + built UI + agent, so the ONE
# installer installs the complete program (desktop icon opens the
# local UI, scans this device directly) plus the website agent.
APP_FILES = ["app.py", "collectors.py", "parsers.py", "inference.py",
             "history.py", "scanner.py", "analytics.py", "analysis.py",
             "byte.py", "guide.html", "legacy.html",
             "data/sample_history.csv", "data/known_bad_hashes.txt",
             "scanner_downloads/full_scanner.py"]
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    for name in APP_FILES:
        z.write(ROOT / name, name)
    for f in sorted((ROOT / "frontend/dist").rglob("*")):
        if f.is_file():
            z.write(f, "frontend/dist/" + str(f.relative_to(ROOT / "frontend/dist")))
app_b64 = base64.b64encode(buf.getvalue()).decode()
app_lines = textwrap.wrap(app_b64, 76)
app_quoted = "".join(f'"{l}"\n' for l in app_lines)

linux = """#!/bin/sh
# Laptop Longevity Agent -- ONE file installer (Linux). Double-click /
# run once. No terminal needed after this, no admin, no second file:
# the agent is embedded below. Registers laptop-longevity:// so the
# website Scan button launches the agent and auto-pairs.
set -e
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found. Install python3, then run this again."
  echo "Nothing was installed, scanned or uploaded."
  exit 1
fi
INSTALL_DIR="$HOME/.local/share/laptop-longevity-agent"
APPS="$HOME/.local/share/applications"
mkdir -p "$INSTALL_DIR" "$APPS"
python3 - "$INSTALL_DIR/full_scanner.py" <<'AGENTPY'
import base64, sys
data = (
""" + quoted + """)
open(sys.argv[1], "wb").write(base64.b64decode(data))
AGENTPY
cat > "$INSTALL_DIR/start-agent.sh" <<'EOF'
#!/bin/sh
cd "$(dirname "$0")"
exec python3 full_scanner.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-agent.sh"
# Full local app (UI + backend) embedded in this same installer.
mkdir -p "$INSTALL_DIR/app"
python3 - "$INSTALL_DIR/app" <<'APPPY'
import base64, io, sys, zipfile
data = (
""" + app_quoted + """)
zipfile.ZipFile(io.BytesIO(base64.b64decode(data))).extractall(sys.argv[1])
APPPY
cat > "$INSTALL_DIR/start-app.sh" <<'EOF'
#!/bin/sh
# Double-click icon: opens Laptop Longevity locally in the browser.
cd "$(dirname "$0")/app"
if [ -x ../venv/bin/python ]; then exec ../venv/bin/python app.py "$@"; fi
exec python3 app.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-app.sh"
if [ "$LL_SKIP_DEPS" != "1" ]; then
  if ! python3 -c "import fastapi, uvicorn, psutil" >/dev/null 2>&1; then
    echo "Installing app libraries once (needs internet)..."
    python3 -m venv "$INSTALL_DIR/venv" && \
      "$INSTALL_DIR/venv/bin/pip" install -q fastapi uvicorn python-multipart psutil || \
      echo "Library install failed; check internet and run the installer again."
  fi
fi
cat > "$APPS/laptop-longevity.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Laptop Longevity
Comment=Scan this device and see full hardware reports locally
Exec=$INSTALL_DIR/start-app.sh
Terminal=false
Categories=Utility;
EOF
cat > "$APPS/laptop-longevity-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Laptop Longevity Agent
Comment=Local hardware diagnostics agent (127.0.0.1 only)
Exec=$INSTALL_DIR/start-agent.sh %u
Terminal=false
Categories=Utility;
MimeType=x-scheme-handler/laptop-longevity;
EOF
cat > "$APPS/laptop-longevity-scan.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Scan my device (Laptop Longevity)
Exec=$INSTALL_DIR/start-agent.sh --open-site
Terminal=false
Categories=Utility;
EOF
if command -v xdg-mime >/dev/null 2>&1; then
  xdg-mime default laptop-longevity-agent.desktop x-scheme-handler/laptop-longevity || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
echo "Installed. Go back to the website and click: Scan my device now"
if [ "$LL_NO_START" = "1" ]; then exit 0; fi
echo "Opening Laptop Longevity on this device..."
exec "$INSTALL_DIR/start-app.sh"
"""

macos = """#!/bin/sh
# Laptop Longevity Agent -- ONE file installer (macOS). Double-click
# once. No admin, no second file: agent embedded below. Creates an
# .app registering laptop-longevity:// so the website Scan button
# launches the agent and auto-pairs. NOT verified on a real Mac yet.
set -e
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found. Install it from python.org, then run this again."
  exit 1
fi
INSTALL_DIR="$HOME/Library/Application Support/LaptopLongevityAgent"
APP="$HOME/Applications/Laptop Longevity Agent.app"
mkdir -p "$INSTALL_DIR" "$APP/Contents/MacOS"
python3 - "$INSTALL_DIR/full_scanner.py" <<'AGENTPY'
import base64, sys
data = (
""" + quoted + """)
open(sys.argv[1], "wb").write(base64.b64decode(data))
AGENTPY
cat > "$INSTALL_DIR/start-agent.command" <<'EOF'
#!/bin/sh
cd "$(dirname "$0")"
exec python3 full_scanner.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-agent.command"
mkdir -p "$INSTALL_DIR/app"
python3 - "$INSTALL_DIR/app" <<'APPPY'
import base64, io, sys, zipfile
data = (
""" + app_quoted + """)
zipfile.ZipFile(io.BytesIO(base64.b64decode(data))).extractall(sys.argv[1])
APPPY
cat > "$INSTALL_DIR/start-app.command" <<'EOF'
#!/bin/sh
cd "$(dirname "$0")/app"
if [ -x ../venv/bin/python ]; then exec ../venv/bin/python app.py "$@"; fi
exec python3 app.py "$@"
EOF
chmod +x "$INSTALL_DIR/start-app.command"
if [ "$LL_SKIP_DEPS" != "1" ]; then
  if ! python3 -c "import fastapi, uvicorn, psutil" >/dev/null 2>&1; then
    echo "Installing app libraries once (needs internet)..."
    python3 -m venv "$INSTALL_DIR/venv" && \
      "$INSTALL_DIR/venv/bin/pip" install -q fastapi uvicorn python-multipart psutil || \
      echo "Library install failed; check internet and run the installer again."
  fi
fi
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Laptop Longevity Agent</string>
<key>CFBundleIdentifier</key><string>app.laptop-longevity.agent</string>
<key>CFBundleExecutable</key><string>agent</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleURLTypes</key><array><dict>
<key>CFBundleURLName</key><string>Laptop Longevity</string>
<key>CFBundleURLSchemes</key><array><string>laptop-longevity</string></array>
</dict></array>
</dict></plist>
EOF
cat > "$APP/Contents/MacOS/agent" <<EOF
#!/bin/sh
case "\$1" in
  laptop-longevity://*) exec "$INSTALL_DIR/start-agent.command" "\$@" ;;
  *) exec "$INSTALL_DIR/start-app.command" "\$@" ;;
esac
EOF
chmod +x "$APP/Contents/MacOS/agent"
LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
[ -x "$LSREG" ] && "$LSREG" -f "$APP" >/dev/null 2>&1 || true
echo "Installed. Go back to the website and click: Scan my device now"
if [ "$LL_NO_START" = "1" ]; then exit 0; fi
exec "$INSTALL_DIR/start-app.command"
"""

win_lines = "\r\n".join(f'echo {l}>>"%INSTALL_DIR%\\agent.b64"' for l in lines)
win_app_lines = "\r\n".join(f'echo {l}>>"%INSTALL_DIR%\\app.b64"' for l in app_lines)
windows = f"""@echo off
rem Laptop Longevity Agent -- ONE file installer (Windows). Double-click
rem once. No admin, no second file: agent embedded below. Registers
rem laptop-longevity:// (HKCU) so the website Scan button launches the
rem agent and auto-pairs. NOT verified on a real Windows machine yet.
setlocal
set "INSTALL_DIR=%LOCALAPPDATA%\\LaptopLongevityAgent"
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if exist "%INSTALL_DIR%\\agent.b64" del "%INSTALL_DIR%\\agent.b64"
{win_lines}
certutil -decode "%INSTALL_DIR%\\agent.b64" "%INSTALL_DIR%\\full_scanner.py" >nul
if errorlevel 1 ( echo Could not unpack the agent. & pause & exit /b 1 )
del "%INSTALL_DIR%\\agent.b64"
rem Full local app embedded in this same installer.
if exist "%INSTALL_DIR%\\app.b64" del "%INSTALL_DIR%\\app.b64"
{win_app_lines}
certutil -decode "%INSTALL_DIR%\\app.b64" "%INSTALL_DIR%\\app.zip" >nul
powershell -NoProfile -NonInteractive -Command "Expand-Archive -Force '%INSTALL_DIR%\\app.zip' '%INSTALL_DIR%\\app'"
del "%INSTALL_DIR%\\app.b64" "%INSTALL_DIR%\\app.zip"
> "%INSTALL_DIR%\\start-app.bat" echo @echo off
>> "%INSTALL_DIR%\\start-app.bat" echo cd /d "%%~dp0app"
>> "%INSTALL_DIR%\\start-app.bat" echo if exist ..\\venv\\Scripts\\python.exe ( ..\\venv\\Scripts\\python.exe app.py %%* & exit /b %%errorlevel%% )
>> "%INSTALL_DIR%\\start-app.bat" echo where py ^>nul 2^>nul
>> "%INSTALL_DIR%\\start-app.bat" echo if %%errorlevel%%==0 ( py -3 app.py %%* & exit /b %%errorlevel%% )
>> "%INSTALL_DIR%\\start-app.bat" echo python app.py %%*
if not defined LL_SKIP_DEPS (
  py -3 -c "import fastapi, uvicorn, psutil" >nul 2>nul || python -c "import fastapi, uvicorn, psutil" >nul 2>nul || (
    echo Installing app libraries once ^(needs internet^)...
    py -3 -m venv "%INSTALL_DIR%\\venv" || python -m venv "%INSTALL_DIR%\\venv"
    "%INSTALL_DIR%\\venv\\Scripts\\pip" install -q fastapi uvicorn python-multipart psutil
  )
)
copy /Y "%INSTALL_DIR%\\start-app.bat" "%USERPROFILE%\\Desktop\\Laptop Longevity.bat" >nul
> "%INSTALL_DIR%\\start-agent.bat" echo @echo off
>> "%INSTALL_DIR%\\start-agent.bat" echo cd /d "%%~dp0"
>> "%INSTALL_DIR%\\start-agent.bat" echo where py ^>nul 2^>nul
>> "%INSTALL_DIR%\\start-agent.bat" echo if %%errorlevel%%==0 ( py -3 full_scanner.py %%* & exit /b %%errorlevel%% )
>> "%INSTALL_DIR%\\start-agent.bat" echo where python ^>nul 2^>nul
>> "%INSTALL_DIR%\\start-agent.bat" echo if %%errorlevel%%==0 ( python full_scanner.py %%* & exit /b %%errorlevel%% )
>> "%INSTALL_DIR%\\start-agent.bat" echo echo Python 3 was not found. Install it from https://www.python.org/downloads/ and tick Add python.exe to PATH.
>> "%INSTALL_DIR%\\start-agent.bat" echo pause
reg add "HKCU\\Software\\Classes\\laptop-longevity" /ve /d "URL:Laptop Longevity Agent" /f >nul
reg add "HKCU\\Software\\Classes\\laptop-longevity" /v "URL Protocol" /d "" /f >nul
reg add "HKCU\\Software\\Classes\\laptop-longevity\\shell\\open\\command" /ve /d "\\"%INSTALL_DIR%\\start-agent.bat\\" \\"%%1\\"" /f >nul
copy /Y "%INSTALL_DIR%\\start-agent.bat" "%USERPROFILE%\\Desktop\\Laptop Longevity Agent.bat" >nul
echo Installed. Go back to the website and click: Scan my device now
if defined LL_NO_START exit /b 0
echo Opening Laptop Longevity on this device...
call "%INSTALL_DIR%\\start-app.bat"
endlocal
"""

out = ROOT / "scanner_downloads"
(out / "install-agent-linux.sh").write_text(linux)
(out / "install-agent-macos.command").write_text(macos)
(out / "install-agent-windows.bat").write_bytes(windows.encode())
print("installers built", len(scanner), "bytes scanner,", len(buf.getvalue()), "bytes app zip")
