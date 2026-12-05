#!/usr/bin/env Rscript
# Only load packages and check the public entry point; do not run an analysis.
packages <- c("knitr", "ape", "bigmemory", "EMMREML", "genetics", "gplots",
              "htmltools", "lme4", "plotly", "RcppArmadillo", "scatterplot3d",
              "snowfall", "Matrix", "MASS", "magrittr", "multtest", "snpStats", "GAPIT")
missing <- packages[!vapply(packages, requireNamespace, logical(1), quietly=TRUE)]
if (length(missing)) stop("Missing packages: ", paste(missing, collapse=", "))
stopifnot(as.character(packageVersion("GAPIT")) == "4.1.0")
stopifnot(as.character(packageVersion("EMMREML")) == "3.1")
stopifnot(is.function(getExportedValue("GAPIT", "GAPIT")))
package_path <- normalizePath(find.package("GAPIT"))
library_path <- normalizePath(file.path(Sys.getenv("CONDA_PREFIX"), "lib/R/library"))
stopifnot(startsWith(package_path, paste0(library_path, "/")))
cat("PASS: GAPIT ", as.character(packageVersion("GAPIT")), "\n", sep="")
cat("Package path: ", package_path, "\n", sep="")
cat("R: ", R.version.string, "\n", sep="")
cat("PASS: GAPIT dependencies and exported function. Real GWAS not yet verified.\n")
