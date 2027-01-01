"""Enregistrement du document, sans jamais écraser un fichier existant."""
import io
from pathlib import Path

MULTIPAGE = ("pdf", "tif")  # un seul fichier pour toutes les pages


def free_paths(folder, name, extension, pages=1):
    """Chemins libres : nom.pdf, sinon nom_2.pdf…

    En JPEG et PNG, un document de plusieurs pages donne nom_p1.jpg, nom_p2.jpg…
    """
    folder = Path(folder).expanduser()
    suffixes = [""]
    if pages > 1 and extension not in MULTIPAGE:
        suffixes = [f"_p{i + 1}" for i in range(pages)]
    base, number = name, 2
    while True:
        paths = [folder / f"{base}{suffix}.{extension}" for suffix in suffixes]
        if not any(path.exists() for path in paths):
            return paths
        base = f"{name}_{number}"
        number += 1


def _encode(images, dpi, extension):
    """Contenu des fichiers à écrire."""
    if extension in MULTIPAGE:
        first, rest = images[0], images[1:]
        black_and_white = first.mode == "1"
        data = io.BytesIO()
        if extension == "pdf":
            # `quality` ne vaut que pour le JPEG ; Pillow récent le refuse en noir et blanc.
            options = {} if black_and_white else {"quality": 88}
            first.save(data, "PDF", resolution=dpi, save_all=True, append_images=rest, **options)
        else:
            first.save(data, "TIFF", dpi=(dpi, dpi), save_all=True, append_images=rest,
                       compression="group4" if black_and_white else "tiff_lzw")
        return [data.getvalue()]
    contents = []
    for image in images:
        data = io.BytesIO()
        if extension == "jpg":
            source = image.convert("L") if image.mode == "1" else image
            source.save(data, "JPEG", quality=90, dpi=(dpi, dpi))
        else:
            image.save(data, "PNG", dpi=(dpi, dpi))
        contents.append(data.getvalue())
    return contents


def save(images, dpi, folder, name, extension):
    """Écrit les pages et renvoie la liste des fichiers créés."""
    contents = _encode(images, dpi, extension)
    Path(folder).expanduser().mkdir(parents=True, exist_ok=True)
    while True:
        created = []
        try:
            for path, content in zip(free_paths(folder, name, extension, len(images)), contents):
                with open(path, "xb") as handle:
                    created.append(path)
                    handle.write(content)
            return created
        except OSError as error:
            # Pas de document tronqué (disque plein…) : on retire ce qu'on vient d'écrire.
            for path in created:
                path.unlink(missing_ok=True)
            if not isinstance(error, FileExistsError):
                raise
