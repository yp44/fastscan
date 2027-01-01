#!/bin/sh
# Installe FastScan pour l'utilisateur courant (sudo sert seulement aux paquets).
set -eu
cd "$(dirname "$0")"

if [ "$(id -u)" = 0 ]; then
    echo "Lancez ce script sans sudo : il le demandera pour les paquets." >&2
    exit 1
fi

if command -v apt-get >/dev/null; then
    sudo apt-get update
    sudo apt-get install -y python3-pyqt6 python3-pil sane-utils libsane-hpaio \
        tesseract-ocr tesseract-ocr-fra
elif command -v dnf >/dev/null; then
    sudo dnf install -y python3-pyqt6 python3-pillow sane-backends hplip \
        tesseract tesseract-langpack-fra
elif command -v pacman >/dev/null; then
    sudo pacman -S --needed python-pyqt6 python-pillow sane hplip \
        tesseract tesseract-data-fra
else
    echo "Distribution non reconnue. Installez vous-même : PyQt6, Pillow," \
         "scanimage (SANE), HPLIP et Tesseract avec le français." >&2
fi

python=${PYTHON:-/usr/bin/python3}
"$python" -c 'import PyQt6.QtWidgets, PIL' || {
    echo "PyQt6 ou Pillow manque pour $python." >&2
    exit 1
}

data="${XDG_DATA_HOME:-$HOME/.local/share}"
bin="$HOME/.local/bin"
mkdir -p "$data/fastscan/fastscan" "$data/applications" "$bin"
cp fastscan/*.py "$data/fastscan/fastscan/"

cat > "$bin/fastscan" <<EOF
#!/bin/sh
PYTHONPATH="$data/fastscan" exec "$python" -m fastscan "\$@"
EOF
chmod +x "$bin/fastscan"

cat > "$data/applications/fastscan.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=FastScan
Comment=Numériser et nommer des documents à la barre d'espace
Exec="$bin/fastscan"
Icon=scanner
Categories=Office;Graphics;Scanning;
StartupWMClass=fastscan
EOF

echo "FastScan est installé : cherchez-le dans le menu des applications,"
echo "ou lancez $bin/fastscan"
