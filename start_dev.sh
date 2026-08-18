#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

python_command=".venv/bin/python"
if [[ ! -x "$python_command" ]]; then
    echo "未找到项目虚拟环境，请先执行："
    echo "  python3 -m venv .venv"
    echo "  .venv/bin/python -m pip install -r requirements.txt"
    exit 1
fi

"$python_command" -m app.scripts.create_tables
"$python_command" -m app.scripts.seed_demo_data
"$python_command" -m app.scripts.seed_knowledge_data
exec "$python_command" -m uvicorn app.main:app --reload
