#!/bin/sh
# macOS / Linux: ./run.sh            一键生成
#                ./run.sh editor     打开编辑器
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || exit 1
fi
.venv/bin/python -c "from PIL import Image, ImageFont; assert hasattr(Image, 'Resampling')" 2>/dev/null \
  || .venv/bin/python -m pip install -r requirements.txt || exit 1
exec .venv/bin/python playlist.py "$@"
