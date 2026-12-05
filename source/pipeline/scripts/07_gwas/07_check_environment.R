#!/usr/bin/env Rscript
missing <- c("data.table", "circlize")
missing <- missing[!vapply(missing,requireNamespace,logical(1),quietly=TRUE)]
if (length(missing)) stop("Missing R packages: ",paste(missing,collapse=", "),
                          ". Install in the activated R environment before running GWAS.")
source_file <- Sys.getenv("GAPIT_SOURCE", "")
if (nzchar(source_file) && !file.exists(source_file)) stop("GAPIT_SOURCE does not exist: ",source_file)
if (!nzchar(source_file) && !requireNamespace("GAPIT",quietly=TRUE)) {
  stop("GAPIT is unavailable: install GAPIT or set GAPIT_SOURCE=/path/to/gapit_functions.txt")
}
cat("[INFO] GWAS R dependencies and GAPIT source are available\n")
