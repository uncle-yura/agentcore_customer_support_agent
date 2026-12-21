#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
mkdir -p .build
python="${1:-${VIRTUAL_ENV:-.build/test-venv}/bin/python}"
"$python" - <<'PY'
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

source = Path('src/tools')
for tool in ('get_order', 'get_customer', 'refund_customer'):
    with ZipFile(f'.build/{tool}.zip', 'w', ZIP_DEFLATED) as output:
        for name in ('__init__.py', 'utils.py', f'{tool}.py'):
            output.writestr(ZipInfo(f'tools/{name}'), (source / name).read_bytes(), compress_type=ZIP_DEFLATED)
PY
