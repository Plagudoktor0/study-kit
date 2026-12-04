"""Show pictures (announcement images) inside the window."""

import tkinter as tk
from pathlib import Path


def load_photo(path, max_width: int = 640, master=None):
    """A picture file as something a Tk widget can show, shrunk to `max_width`.

    Returns None when the file cannot be shown (the caller then offers a link instead).
    """
    path = Path(path)
    try:
        from PIL import Image, ImageTk

        with Image.open(path) as image:
            image.load()
            image = image.convert("RGBA") if image.mode in ("P", "LA") else image
            if image.width > max_width:
                height = max(1, round(image.height * max_width / image.width))
                image = image.resize((max_width, height), Image.LANCZOS)
            return ImageTk.PhotoImage(image, master=master)
    except ImportError:  # no Pillow: Tk itself reads PNG and GIF
        pass
    except Exception:  # noqa: BLE001 - a broken file must not break the window
        return None
    try:
        photo = tk.PhotoImage(file=str(path), master=master)
    except tk.TclError:
        return None
    if photo.width() > max_width:
        photo = photo.subsample(-(-photo.width() // max_width))
    return photo


def open_file(path) -> None:
    """Open a file in the program the system uses for it."""
    import os
    import subprocess
    import sys

    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)
