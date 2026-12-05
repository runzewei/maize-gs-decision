#!/usr/bin/env bash
# Install a local GAPIT package into the active maize_gs_decision Conda environment.
set -euo pipefail

if [[ "${CONDA_DEFAULT_ENV:-}" != "maize_gs_decision" || -z "${CONDA_PREFIX:-}" ]]; then
  echo "请先运行: conda activate maize_gs_decision" >&2
  exit 2
fi
for executable in R Rscript; do
  path="$(command -v "$executable" || true)"
  if [[ "$path" != "$CONDA_PREFIX/"* ]]; then
    echo "$executable 未来自当前 Conda 环境: ${path:-missing}" >&2
    exit 2
  fi
done

# A previously installed GAPIT is already sufficient; keep setup idempotent.
if Rscript -e 'stopifnot(requireNamespace("GAPIT", quietly=TRUE)); cat("GAPIT ", as.character(packageVersion("GAPIT")), "\n", sep="")' >/dev/null 2>&1; then
  Rscript -e 'cat("已安装 GAPIT ", as.character(packageVersion("GAPIT")), "，包路径: ", find.package("GAPIT"), "，R: ", R.home(), "\n", sep="")'
  exit 0
fi

source_path="${1:-}"
if [[ -z "$source_path" ]]; then
  echo "当前环境尚无 GAPIT。用法: bash scripts/install_gapit.sh /path/to/GAPIT 或 /path/to/GAPIT_4.1.0.tar.gz" >&2
  exit 2
fi
if [[ ! -d "$source_path" && ! -f "$source_path" ]]; then
  echo "GAPIT 源文件不存在: $source_path" >&2
  exit 2
fi
source_path="$(realpath "$source_path")"

# Install only missing CRAN dependencies into the R library of this Conda environment.
Rscript "$(dirname "$0")/install_gapit_dependencies.R"

if [[ -d "$source_path" ]]; then
  if [[ ! -f "$source_path/DESCRIPTION" ]]; then
    echo "GAPIT 源码目录缺少 DESCRIPTION: $source_path" >&2
    exit 2
  fi
  workdir="$(mktemp -d)"
  trap 'rm -rf "$workdir"' EXIT
  (cd "$workdir" && R CMD build "$source_path")
  shopt -s nullglob
  archives=("$workdir"/GAPIT_*.tar.gz)
  if (( ${#archives[@]} != 1 )); then
    echo "R CMD build 未生成唯一的 GAPIT 安装包" >&2
    exit 1
  fi
  package_archive="${archives[0]}"
else
  case "$source_path" in
    *.tar.gz) package_archive="$source_path" ;;
    *) echo "请提供 GAPIT 源码目录或 .tar.gz 安装包" >&2; exit 2 ;;
  esac
fi

R CMD INSTALL --library="$CONDA_PREFIX/lib/R/library" "$package_archive"
Rscript -e 'stopifnot(requireNamespace("GAPIT", quietly=TRUE)); cat("GAPIT ", as.character(packageVersion("GAPIT")), "，包路径: ", find.package("GAPIT"), "，R: ", R.home(), "\n", sep="")'
