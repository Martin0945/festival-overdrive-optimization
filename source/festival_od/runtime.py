"""Where the program's files are and how it prints: the same code runs from the source folder (Windows or WSL) and as
the packed analyze\\festival_od.exe (festival_od.spec)."""
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))        # the PyInstaller build


def resource_dir():
    """The folder with config.json, video/video_config.json and video/ocr.ps1."""
    if FROZEN:
        return os.path.join(sys._MEIPASS, "festival_od")
    return os.path.dirname(os.path.abspath(__file__))


def app_dir():
    """The folder that holds songs/: the project (above source/), or the folder of FestivalOD.exe (above analyze\\)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(sys.executable) if FROZEN else resource_dir()))


def rel_path(path):
    """The path from the current folder for messages; the full one when it is on another Windows drive."""
    try:
        return os.path.relpath(path)
    except ValueError:
        return os.path.abspath(path)


def setup_output():
    """UTF-8 output, line by line: a pipe on Windows would use the ANSI code page (a song title can have characters it
    lacks) and hold the progress lines back until the end."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
