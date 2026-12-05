#!/usr/bin/env Rscript

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3L) {
  stop("Usage: Rscript 01_plot_snp_density.R snp_positions.tsv reference.fa.fai output_dir")
}
if (!requireNamespace("CMplot", quietly = TRUE)) {
  stop("CMplot is not installed. Install it in the project R environment first.")
}

position_file <- args[[1]]
fai_file <- args[[2]]
out_dir <- args[[3]]
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
normalize_chr <- function(x) sub("^chr", "", trimws(as.character(x)), ignore.case = TRUE)

fai <- read.table(fai_file, sep = "\t", header = FALSE, quote = "",
                  comment.char = "", stringsAsFactors = FALSE)
if (ncol(fai) < 2L) stop("FAI needs chromosome and length columns")
fai <- data.frame(chr = normalize_chr(fai[[1]]), length_bp = as.numeric(fai[[2]]))
fai <- fai[fai$chr %in% as.character(1:10), ]
if (nrow(fai) != 10L || anyDuplicated(fai$chr)) {
  stop("FAI must contain exactly one length entry for each chromosome 1..10")
}
fai <- fai[order(as.integer(fai$chr)), ]

positions <- read.table(position_file, sep = "\t", header = TRUE,
                        stringsAsFactors = FALSE, check.names = FALSE)
if (!all(c("Chromosome", "Position") %in% names(positions))) {
  stop("Expected Chromosome and Position columns")
}
positions$Chromosome <- normalize_chr(positions$Chromosome)
positions$Position <- suppressWarnings(as.numeric(positions$Position))
positions <- positions[positions$Chromosome %in% as.character(1:10), ]
if (!nrow(positions) || anyNA(positions$Position)) stop("No valid Chr1..Chr10 SNP positions")
chrom_length <- setNames(fai$length_bp, fai$chr)
if (any(positions$Position <= 0 | positions$Position > chrom_length[positions$Chromosome])) {
  stop("SNP positions exceed the FAI chromosome bounds; check genome build")
}

# A marker's ID is added only after duplicate physical positions are removed.
positions <- unique(positions[, c("Chromosome", "Position")])
positions <- positions[order(as.integer(positions$Chromosome), positions$Position), ]
data <- data.frame(SNP = paste0("SNP_", seq_len(nrow(positions))),
                   Chromosome = as.integer(positions$Chromosome),
                   Position = as.integer(positions$Position))
write.table(data, file.path(out_dir, "CMplot_input.tsv"), sep = "\t",
            row.names = FALSE, quote = FALSE)

old_wd <- getwd()
setwd(out_dir)
for (fmt in c("pdf", "png")) {
  CMplot::CMplot(data, plot.type = "d", bin.size = 1e6,
                 col = c("darkgreen", "yellow", "red"),
                 # DensityPlot places custom labels from bottom to top.
                 # Use its default chromosome labels to keep rows aligned.
                 chr.labels = NULL, chr.border = TRUE,
                 file = fmt, file.name = "SNP_density_1Mb",
                 file.output = TRUE, dpi = 300, width = 12, height = 6,
                 verbose = TRUE)
}
cat("[INFO] SNP density counts markers per 1 Mb; this is not gene coverage or sequencing depth.\n")
cat("[DONE] Density figures:", normalizePath(getwd()), "\n")
setwd(old_wd)
