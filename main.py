# main.py
import sys

# Console output includes emoji and viewers' chat messages. When it's redirected
# to a file, Windows would otherwise use a code page that can't encode them and
# the print would crash the command. Done before importing the bot, which
# prints while it loads.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from bot.app import run  # noqa: E402

if __name__ == "__main__":
    run()
