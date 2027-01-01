"""Pilotage du scanner via `scanimage` (SANE) : même chemin que HPLIP."""
import io
import os
import re
import signal
import subprocess
import threading

from PIL import Image

MM = 25.4
DEFAULT_BED = (215.9, 297.0)
MODE_NAMES = {
    "color": ("color", "24bit color", "24-bit color"),
    "gray": ("gray", "grayscale", "true gray", "8-bit grayscale"),
    "lineart": ("lineart", "black & white", "binary", "monochrome"),
}


class ScanError(Exception):
    pass


class Cancelled(Exception):
    pass


def _env():
    return {**os.environ, "LC_ALL": "C"}


def _run(args, timeout):
    try:
        return subprocess.run(["scanimage", *args], capture_output=True, text=True,
                              errors="replace", env=_env(), timeout=timeout)
    except FileNotFoundError:
        raise ScanError("Le programme « scanimage » est absent : installez sane-utils.")
    except subprocess.TimeoutExpired:
        raise ScanError("Le scanner ne répond pas. Éteignez-le puis rallumez-le.")


def list_devices():
    """[(identifiant SANE, nom lisible)], HP d'abord, sans les webcams."""
    out = _run(["-f", "%d|%v %m%n"], 90).stdout
    devices = [tuple(line.split("|", 1)) for line in out.splitlines() if "|" in line]
    devices = [(d, n.replace("_", " ")) for d, n in devices if not d.startswith("v4l")]
    return sorted(devices, key=lambda dev: not dev[0].startswith("hpaio"))


def parse_capabilities(text):
    """Extrait modes, résolutions et taille de la vitre de `scanimage -A`."""
    caps = {"modes": {}, "resolutions": [], "width": DEFAULT_BED[0], "height": DEFAULT_BED[1]}
    if m := re.search(r"^\s+--mode (.+?)(?: \[[^\]]*\])?\s*$", text, re.M):
        for value in m.group(1).split("|"):
            for key, names in MODE_NAMES.items():
                if value.strip().lower() in names:
                    caps["modes"].setdefault(key, value.strip())
    if m := re.search(r"^\s+--resolution (?:auto\|)?([\d.|]+?)(?:\.\.([\d.]+))?dpi", text, re.M):
        if m.group(2):
            low, high = float(m.group(1)), float(m.group(2))
            caps["resolutions"] = [r for r in (75, 100, 150, 200, 300, 400, 600, 1200)
                                   if low <= r <= high]
        else:
            caps["resolutions"] = sorted({int(float(r)) for r in m.group(1).split("|") if r})
    for option, key in (("x", "width"), ("y", "height")):
        if m := re.search(rf"^\s+-{option} [\d.]+\.\.([\d.]+)mm", text, re.M):
            caps[key] = float(m.group(1))
    return caps


def capabilities(device):
    result = _run(["-d", device, "-A"], 90)
    if result.returncode:
        raise ScanError(explain(result.stderr))
    return parse_capabilities(result.stdout)


def explain(stderr):
    """Traduit les erreurs SANE fréquentes."""
    text = stderr.lower()
    if "busy" in text:
        return "Le scanner est occupé. Fermez les autres logiciels de scan et réessayez."
    if "access" in text and "denied" in text:
        return "Accès au scanner refusé : vérifiez les droits de votre utilisateur."
    if "cover" in text:
        return "Le capot du scanner est ouvert."
    if "open of device" in text or "no scanners were identified" in text:
        return "Scanner injoignable. Vérifiez qu'il est allumé et branché, puis « Détecter »."
    if "i/o" in text:
        return "Erreur de communication avec le scanner. Éteignez-le puis rallumez-le."
    lines = [line for line in re.split(r"[\r\n]+", stderr)
             if line.strip() and not line.startswith("Progress")]
    return "Échec du scan : " + (lines[-1].strip() if lines else "erreur inconnue")


class Scan:
    """Un passage de scanner, annulable depuis un autre fil."""

    def __init__(self, device, caps, resolution, mode, area):
        self.caps = caps
        resolutions = caps.get("resolutions")
        self.dpi = min(resolutions, key=lambda r: abs(r - resolution)) if resolutions else resolution
        x, y, w, h = area
        self.args = ["scanimage", "-d", device, "--format=pnm", "-p"]
        modes = caps.get("modes", {})
        if modes:
            self.args += ["--mode", modes.get(mode) or next(iter(modes.values()))]
        self.args += ["--resolution", str(self.dpi), "-l", f"{x:.2f}", "-t", f"{y:.2f}",
                      "-x", f"{w:.2f}", "-y", f"{h:.2f}"]
        self._process = None
        self._cancelled = False
        self._lock = threading.Lock()

    def cancel(self):
        with self._lock:
            # Un seul SIGINT : scanimage rend alors proprement la main au scanner.
            if not self._cancelled and self._process and self._process.poll() is None:
                self._process.send_signal(signal.SIGINT)
            self._cancelled = True

    def run(self, progress=lambda percent: None):
        with self._lock:
            if self._cancelled:
                raise Cancelled
            try:
                self._process = subprocess.Popen(self.args, stdout=subprocess.PIPE,
                                                 stderr=subprocess.PIPE, env=_env())
            except FileNotFoundError:
                raise ScanError("Le programme « scanimage » est absent : installez sane-utils.")
        chunks = []
        reader = threading.Thread(
            target=lambda: chunks.append(self._process.stdout.read()), daemon=True)
        reader.start()
        errors = b""
        while block := self._process.stderr.read1(4096):
            errors += block
            if found := re.findall(rb"Progress: ([\d.]+)%", errors[-200:]):
                progress(min(100, int(float(found[-1]))))
        reader.join()
        code = self._process.wait()
        self._process.stdout.close()
        self._process.stderr.close()
        if self._cancelled:
            raise Cancelled
        if code:
            raise ScanError(explain(errors.decode(errors="replace")))
        try:
            image = Image.open(io.BytesIO(chunks[0]))
            image.load()
        except (OSError, ValueError, SyntaxError):
            raise ScanError("Le scanner a renvoyé une image incomplète. Réessayez.")
        return image


def union(a, b):
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return [x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y]


def crop_mm(image, area, zone, dpi):
    """Découpe `zone` dans l'image de `area` (toutes deux en mm sur la vitre)."""
    k = dpi / MM
    box = [round((zone[0] - area[0]) * k), round((zone[1] - area[1]) * k),
           round((zone[0] + zone[2] - area[0]) * k), round((zone[1] + zone[3] - area[1]) * k)]
    left = min(max(0, box[0]), image.width - 1)
    top = min(max(0, box[1]), image.height - 1)
    right = max(left + 1, min(box[2], image.width))
    bottom = max(top + 1, min(box[3], image.height))
    return image.crop((left, top, right, bottom))
