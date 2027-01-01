"""Enregistrement du document, sans jamais écraser un fichier existant."""
import io
from pathlib import Path

FORMATS = {"pdf": "PDF", "jpg": "JPEG", "png": "PNG", "tif": "TIFF"}


def free_path(folder, name, extension):
    """Premier nom libre : nom.pdf, nom_2.pdf, nom_3.pdf…"""
    folder = Path(folder).expanduser()
    path, number = folder / f"{name}.{extension}", 2
    while path.exists():
        path = folder / f"{name}_{number}.{extension}"
        number += 1
    return path


def save(image, dpi, folder, name, extension):
    data = io.BytesIO()
    if extension == "pdf":
        # `quality` ne vaut que pour le JPEG ; Pillow récent le refuse en noir et blanc.
        options = {} if image.mode == "1" else {"quality": 88}
        image.save(data, "PDF", resolution=dpi, **options)
    elif extension == "jpg":
        source = image.convert("L") if image.mode == "1" else image
        source.save(data, "JPEG", quality=90, dpi=(dpi, dpi))
    elif extension == "png":
        image.save(data, "PNG", dpi=(dpi, dpi))
    else:
        image.save(data, "TIFF", dpi=(dpi, dpi),
                   compression="group4" if image.mode == "1" else "tiff_lzw")
    Path(folder).expanduser().mkdir(parents=True, exist_ok=True)
    while True:
        path = free_path(folder, name, extension)
        try:
            handle = open(path, "xb")
        except FileExistsError:
            continue
        try:
            with handle:
                handle.write(data.getvalue())
        except OSError:
            path.unlink(missing_ok=True)  # pas de fichier tronqué (disque plein…)
            raise
        return path
