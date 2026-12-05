#!/usr/bin/env bash
set -euo pipefail
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace_dir="${1:?请指定现有工作区目录}"
python3 "$package_dir/install.py" --root "$workspace_dir" --check
python3 "$package_dir/install.py" --root "$workspace_dir"
cd -- "$workspace_dir"
python3 manage.py start
docker compose exec -T app python -m decision.registration_healthcheck --self-test
docker compose exec -T code-runner /opt/conda/envs/maize_gs_decision/bin/python /runner/decision/python_plot_runner.py --excel-self-test
