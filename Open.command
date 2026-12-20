#!/bin/zsh
set -eu
cd "$(dirname "$0")"
python3 -m civ demo
open .state/demo.html
