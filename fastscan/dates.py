"""Lecture d'une date dans une image, et génération des noms de fichiers."""
import difflib
import io
import os
import re
import subprocess
import unicodedata
from datetime import date
from functools import lru_cache

from PIL import Image, ImageOps

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
          "août", "septembre", "octobre", "novembre", "décembre"]
MONTHS_SHORT = ["janv", "févr", "mars", "avr", "mai", "juin", "juil",
                "août", "sept", "oct", "nov", "déc"]
_ENGLISH = ["january", "february", "march", "april", "may", "june", "july",
            "august", "september", "october", "november", "december"]

# Essayés quand le format demandé ne donne rien ; le résultat est alors « à vérifier ».
FALLBACK_FORMATS = ["%d/%m/%Y", "%d %B %Y", "%Y-%m-%d", "%d/%m/%y"]

# Confusions courantes de l'OCR entre lettres et chiffres.
_FIX = str.maketrans("OoQIl|!SsBZz", "000111155822")
_D = r"[0-9OoQIl|!SsBZz]"


def _plain(text):
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


_MONTH_NAMES = {_plain(name): i % 12 + 1
                for i, name in enumerate(MONTHS + _ENGLISH + MONTHS_SHORT)}
_MONTH_NAMES.update({"jan": 1, "fev": 2, "feb": 2, "apr": 4, "jun": 6, "jul": 7,
                     "aug": 8, "sep": 9, "dec": 12})


def _month_number(word):
    word = _plain(word)
    if word in _MONTH_NAMES:
        return _MONTH_NAMES[word]
    close = difflib.get_close_matches(word, _MONTH_NAMES, 1, 0.75)
    return _MONTH_NAMES[close[0]] if close else None


def _tokens(fmt):
    return re.findall(r"%[dmyYbB]|[^%]+|%", fmt)


def check_date_format(fmt):
    """Renvoie un message d'erreur, ou None si le format est utilisable."""
    found = [t for t in _tokens(fmt) if t[0] == "%"]
    if "%" in found:
        return "Variables possibles : %d %m %B %y %Y"
    kinds = ["m" if t in ("%m", "%b", "%B") else t[1].lower() for t in found]
    if sorted(kinds) != ["d", "m", "y"]:
        return "Il faut un jour (%d), un mois (%m ou %B) et une année (%y ou %Y)"
    return None


def _regex(fmt):
    tokens = _tokens(fmt)
    out = [r"(?<![0-9])"]
    for i, token in enumerate(tokens):
        if token in ("%d", "%m"):
            # Collé à un autre nombre (ex. %d%m%Y), il faut exactement 2 chiffres.
            glued = (i and tokens[i - 1][0] == "%") or (
                i + 1 < len(tokens) and tokens[i + 1][0] == "%")
            count = "{2}" if glued else "{1,2}"
            out.append(f"(?P<{token[1]}>{_D}{count})")
            if token == "%d":
                out.append("(?:er)?")
        elif token == "%Y":
            out.append(f"(?P<y>{_D}{{4}})")
        elif token == "%y":
            out.append(f"(?P<y>{_D}{{2}})")
        elif token in ("%b", "%B"):
            out.append(r"(?P<name>[^\W\d_]{3,10})")
        elif 0 < i < len(tokens) - 1:
            # Séparateur : tolérant, l'OCR confond souvent / . - et les espaces.
            # Il reste obligatoire entre deux nombres, sinon « 12 » se lirait « 1/2 ».
            letters = re.search(r"\w", token)
            by_name = {tokens[i - 1], tokens[i + 1]} & {"%b", "%B"}
            least = 0 if by_name else 1
            out.append(f".{{{least},{len(token) + 3}}}?" if letters
                       else f"[\\W_]{{{least},4}}")
    out.append(r"(?![0-9])")
    return re.compile("".join(out))


def parse_date(text, fmt):
    """Cherche dans `text` une date au format `fmt` ; None si rien de valide."""
    if check_date_format(fmt):
        return None
    text = " ".join(text.split())
    regex = _regex(fmt)
    pos = 0
    while match := regex.search(text, pos):
        pos = match.start() + 1
        groups = match.groupdict()
        # Une suite de lettres « corrigées » n'est pas une date.
        if not all(any(c.isdigit() for c in groups[k]) or groups[k] in ("l", "I")
                   for k in ("d", "m", "y") if k in groups):
            continue
        day = int(groups["d"].translate(_FIX))
        year = int(groups["y"].translate(_FIX))
        month = (_month_number(groups["name"]) if "name" in groups
                 else int(groups["m"].translate(_FIX)))
        if len(groups["y"]) == 2:
            year += 2000 if year < 70 else 1900
        if month and 1900 <= year < 2100:
            try:
                return date(year, month, day)
            except ValueError:
                pass
    return None


def parse_typed(text, fmt):
    """Date saisie à la main : format choisi, puis formats usuels."""
    for candidate in [fmt, *FALLBACK_FORMATS, "%d%m%Y", "%d%m%y"]:
        if found := parse_date(text, candidate):
            return found
    return None


def format_date(day, pattern):
    """Remplace %d %m %y %Y %b %B (et %%) dans `pattern`."""
    values = {"%d": f"{day.day:02}", "%m": f"{day.month:02}",
              "%y": f"{day.year % 100:02}", "%Y": f"{day.year:04}",
              "%b": MONTHS_SHORT[day.month - 1], "%B": MONTHS[day.month - 1], "%%": "%"}
    return re.sub(r"%[dmyYbB%]", lambda m: values[m.group()], pattern)


def uses_date(template):
    return any(t != "%%" for t in re.findall(r"%[dmyYbB%]", template))


def clean_filename(name):
    name = re.sub(r"[/\x00-\x1f]", "-", name).strip().lstrip(".")
    while len(name.encode()) > 200:
        name = name[:-1]
    return name


# --- OCR -------------------------------------------------------------------

@lru_cache(maxsize=1)
def _languages():
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                             text=True, timeout=10).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return "eng"
    return "fra" if "fra" in out else "eng"


def _prepare(image, dpi):
    """Niveaux de gris, contraste, environ 300 ppp, marge blanche."""
    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    factor = min(max(300 / dpi, 0.25), 4)
    size = [max(1, round(s * factor)) for s in gray.size]
    return ImageOps.expand(gray.resize(size, Image.LANCZOS), 25, 255)


def _tesseract(image, psm, *extra):
    data = io.BytesIO()
    image.save(data, "PNG", dpi=(300, 300))
    result = subprocess.run(
        ["tesseract", "-", "-", "-l", _languages(), "--psm", str(psm), *extra],
        input=data.getvalue(), capture_output=True, timeout=30,
        # Sur une si petite image, plusieurs fils se gênent si la machine est chargée.
        env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip()[-300:])
    return result.stdout.decode("utf-8", "replace").strip()


def read_date(image, dpi, fmt):
    """Renvoie (date ou None, sûr ?, texte lu)."""
    gray = _prepare(image, dpi)
    binary = gray.point(lambda v: 255 if v > 150 else 0)
    attempts = [(gray, 6), (gray, 7), (binary, 6), (gray, 11)]
    if "%b" not in fmt and "%B" not in fmt:
        attempts.append((gray, 7, "-c", "tessedit_char_whitelist=0123456789/.- "))
    texts = []
    for attempt in attempts:
        text = _tesseract(*attempt)
        texts.append(text)
        if found := parse_date(text, fmt):
            return found, True, text
    for text in texts:
        for fallback in FALLBACK_FORMATS:
            if found := parse_date(text, fallback):
                return found, False, text
    return None, False, next((t for t in texts if t), "")
