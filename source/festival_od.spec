# PyInstaller build of the analyser: ..\FestivalOD\analyze\festival_od.exe with its files beside it.
# It needs neither Python nor WSL on the PC where it runs. Build in this folder with:
#
#   python -m PyInstaller --noconfirm --distpath ..\FestivalOD --workpath build festival_od.spec
#
# (pip install -r requirements.txt pyinstaller; --noconfirm replaces only the analyze folder of the last build)
import cv2

if int(cv2.__version__.split(".")[0]) >= 5:
    raise SystemExit(f"OpenCV {cv2.__version__} reads video colours differently, see requirements.txt")

a = Analysis(
    ["festival_od/frozen.py"],
    pathex=["."],
    datas=[("festival_od/config.json", "festival_od"),
           ("festival_od/video/video_config.json", "festival_od/video"),
           ("festival_od/video/ocr.ps1", "festival_od/video")],
    excludes=["tkinter", "unittest", "pydoc"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="festival_od", console=True, upx=False,
          contents_directory=".")
COLLECT(exe, a.binaries, a.datas, upx=False, name="analyze")
