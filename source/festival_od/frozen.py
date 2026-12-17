"""Entry point of the packed analyze\\festival_od.exe (festival_od.spec): PyInstaller needs a plain script."""
import sys

from festival_od.__main__ import main
from festival_od.runtime import setup_output

if __name__ == "__main__":
    setup_output()
    if sys.argv[1:2] == ["--capture-report"]:            # FestivalOD.exe --capture-test: gaps and repeated frames
        from festival_od.video.source import summary
        for path in sys.argv[2:]:
            print(summary(path))
        sys.exit(0)
    sys.exit(main())
