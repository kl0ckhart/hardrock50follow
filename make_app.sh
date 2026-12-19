#!/bin/bash
# Part of Stentor. SPDX-License-Identifier: GPL-3.0-or-later. No warranty; see LICENSE.
# Makes Stentor start with a double-click.
#   macOS: builds ~/Applications/Stentor.app (Dock, Launchpad, Spotlight).
#   Linux: adds Stentor to the applications menu (~/.local/share/applications).
#
# Run it from the Stentor folder:   ./make_app.sh
# Optional: ./make_app.sh /path/to/python   (the Python that has pyserial and Tk;
#           default: venv/bin/python in the Stentor folder, then
#           ~/hr50/venv/bin/python, then python3)
#
# It only writes those files; nothing in the Stentor folder changes. Run it again
# after moving the Stentor folder or the Python. To remove: delete
# ~/Applications/Stentor.app (macOS) or ~/.local/share/applications/stentor.desktop
# and ~/.local/share/icons/stentor.png (Linux).
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$1" ]; then
    PY="$1"
elif [ -x "$DIR/venv/bin/python" ]; then
    PY="$DIR/venv/bin/python"
elif [ -x "$HOME/hr50/venv/bin/python" ]; then
    PY="$HOME/hr50/venv/bin/python"
else
    PY="$(command -v python3)"
fi

if [ ! -f "$DIR/stentor_gui.py" ]; then
    echo "stentor_gui.py isn't in $DIR - run this from the Stentor folder." >&2
    exit 1
fi
if ! "$PY" -c "import serial, tkinter" 2>/dev/null; then
    echo "$PY can't import pyserial and tkinter. Give the right Python:" >&2
    echo "  ./make_app.sh /path/to/python" >&2
    exit 1
fi
echo "Stentor folder: $DIR"
echo "Python:         $PY"

case "$(uname)" in
Darwin)
    APP="$HOME/Applications/Stentor.app"
    rm -rf "$APP"
    mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
    cat > "$APP/Contents/MacOS/Stentor" <<EOF
#!/bin/bash
# Started from Finder or the Dock there's no Homebrew on PATH; add it.
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
cd "$DIR"
exec "$PY" "$DIR/stentor_gui.py" >> "\$HOME/Library/Logs/Stentor.log" 2>&1
EOF
    chmod +x "$APP/Contents/MacOS/Stentor"
    if [ -f "$DIR/stentor_icon.png" ]; then
        SET="$(mktemp -d)/stentor.iconset"
        mkdir -p "$SET"
        for s in 16 32 128 256 512; do
            sips -z $s $s "$DIR/stentor_icon.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
            d=$((s * 2))
            if [ $d -le 1024 ]; then
                sips -z $d $d "$DIR/stentor_icon.png" \
                    --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
            fi
        done
        iconutil -c icns "$SET" -o "$APP/Contents/Resources/stentor.icns"
        rm -rf "$(dirname "$SET")"
    fi
    cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Stentor</string>
    <key>CFBundleDisplayName</key><string>Stentor</string>
    <key>CFBundleIdentifier</key><string>local.stentor</string>
    <key>CFBundleExecutable</key><string>Stentor</string>
    <key>CFBundleIconFile</key><string>stentor.icns</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
    touch "$APP"  # so Finder and the Dock pick up a new icon
    echo "Made $APP"
    echo "Open it from ~/Applications, Launchpad or Spotlight; drag it to the Dock to keep it there."
    echo "Errors go to ~/Library/Logs/Stentor.log."
    ;;
Linux)
    APPS="$HOME/.local/share/applications"
    ICONS="$HOME/.local/share/icons"
    mkdir -p "$APPS" "$ICONS"
    ICON=utilities-terminal
    if [ -f "$DIR/stentor_icon.png" ]; then
        cp "$DIR/stentor_icon.png" "$ICONS/stentor.png"
        ICON="$ICONS/stentor.png"
    fi
    cat > "$APPS/stentor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Stentor
Comment=HR-50 amplifier and radio control through rigctld
Exec="$PY" "$DIR/stentor_gui.py"
Path=$DIR
Icon=$ICON
Terminal=false
Categories=Network;HamRadio;
StartupWMClass=Stentor
EOF
    chmod +x "$APPS/stentor.desktop"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    echo "Added Stentor to the applications menu ($APPS/stentor.desktop)."
    echo "If it doesn't open, run it once in Terminal to see why:"
    echo "  \"$PY\" \"$DIR/stentor_gui.py\""
    echo "The serial ports need your user in the 'dialout' group:"
    echo "  sudo usermod -aG dialout \$USER   (then log out and back in)"
    ;;
*)
    echo "This script knows macOS and Linux only." >&2
    exit 1
    ;;
esac
