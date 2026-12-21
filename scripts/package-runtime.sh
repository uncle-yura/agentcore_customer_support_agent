#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
python="${1:-${VIRTUAL_ENV:-.build/test-venv}/bin/python}"
if ! "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13) or sys.prefix == sys.base_prefix)' 2>/dev/null; then
    printf 'Expected Python 3.13 from a virtual environment at %s. See infra/README.md.\n' "$python" >&2
    exit 1
fi

stage=.build/runtime
rm -rf "$stage"
mkdir -p "$stage"
uv --cache-dir .build/uv-cache pip install --target "$stage" --python "$python" \
    --python-platform aarch64-manylinux_2_28 --only-binary :all: -r requirements.txt
cp src/agent/main.py "$stage/main.py"
mkdir -p "$stage/src/agent"
cp src/agent/gateway.py src/agent/memory.py "$stage/src/agent/"
"$python" - <<'PY'
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

stage = Path('.build/runtime')
with ZipFile('.build/runtime.zip', 'w', ZIP_DEFLATED) as output:
    launcher = stage / 'bin/opentelemetry-instrument'
    if not launcher.is_file():
        raise SystemExit('ADOT launcher missing; check aws-opentelemetry-distro in requirements.txt')
    launcher_info = ZipInfo(launcher.relative_to(stage).as_posix())
    launcher_info.create_system = 3
    launcher_info.external_attr = 0o100755 << 16
    launcher_data = launcher.read_bytes().split(b'\n', 1)[1]
    output.writestr(launcher_info, b'#!/usr/bin/env python3\n' + launcher_data, compress_type=ZIP_DEFLATED)

    for path in sorted(stage.rglob('*')):
        relative = path.relative_to(stage)
        if path.is_file() and relative.parts[0] != 'bin' and '__pycache__' not in relative.parts:
            output.writestr(ZipInfo(relative.as_posix()), path.read_bytes(), compress_type=ZIP_DEFLATED)
PY
