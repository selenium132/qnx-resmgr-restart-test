#!/usr/bin/env bash
# Static check of the C sources: -Wall -Wextra -Werror, syntax only.
# The QNX headers are not on a host, so tests/stubs/ declares the few names the sources use.
# This checks the code's own syntax and warnings. It does not check it against the real QNX headers.
set -eu
cd "$(dirname "$0")/.."
CC="${CC:-cc}"
for f in src/*.c; do
  "$CC" -fsyntax-only -Wall -Wextra -Werror -Itests/stubs "$f"
  echo "ok   $f"
done
