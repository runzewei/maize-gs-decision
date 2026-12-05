#!/usr/bin/env Rscript
# Run only during explicit setup, never during the analysis pipeline.
cran <- c("knitr", "ape", "bigmemory", "EMMREML", "genetics", "gplots",
          "htmltools", "lme4", "plotly", "RcppArmadillo", "scatterplot3d", "snowfall")
library_dir <- file.path(Sys.getenv("CONDA_PREFIX"), "lib", "R", "library")
if (!dir.exists(library_dir)) stop("当前 Conda R 包目录不存在: ", library_dir)
missing <- cran[!vapply(cran, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing)) {
  message("安装缺少的 CRAN 依赖: ", paste(missing, collapse = ", "))
  install.packages(missing, lib = library_dir, repos = "https://cloud.r-project.org")
}
remaining <- cran[!vapply(cran, requireNamespace, logical(1), quietly = TRUE)]
if (length(remaining)) stop("CRAN 依赖安装后仍缺少: ", paste(remaining, collapse = ", "))
bioc <- c("multtest", "snpStats")
remaining_bioc <- bioc[!vapply(bioc, requireNamespace, logical(1), quietly = TRUE)]
if (length(remaining_bioc)) {
  stop("缺少 Bioconductor 依赖: ", paste(remaining_bioc, collapse = ", "),
       "。请在当前环境安装 bioconductor-multtest 和 bioconductor-snpstats。")
}
message("GAPIT 依赖已就绪；R: ", R.home())
