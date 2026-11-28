"""Enable ``python -m special_parser``."""

import sys

from special_parser.app.cli import main as cli_main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "gui":
        from special_parser.app.gui import main as gui_main

        raise SystemExit(gui_main())
    raise SystemExit(cli_main())
