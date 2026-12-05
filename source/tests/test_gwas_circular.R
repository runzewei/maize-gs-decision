#!/usr/bin/env Rscript
# Logic-only test: exercise the real plot functions with a small circlize shim.
suppressPackageStartupMessages(library(data.table))
root <- tempfile("gwas_run_")
base <- file.path(root, "results", "07_gwas")
dir.create(file.path(base, "input", "2023"), recursive=TRUE)
gm <- rbindlist(lapply(1:10, function(chr) data.table(
  SNP=paste0("m", chr, "_", 1:3), Chromosome=chr,
  Position=c(1, 2000001, 2000002))))
fwrite(gm, file.path(base, "input", "2023", "GM.tsv"), sep="\t")
density_breaks <- c(-Inf,0,5,10,15,20,25,30,35,40,45,Inf)
density_colors <- c("#F1F1F1","#4D9221","#66BD63","#A6D96A","#D9EF8B",
                    "#FFF176","#FDD835","#FB8C00","#F4511E","#D73027","#ED1C24")
bin_bp <- 1e6
chr_col <- rep("#4E79A7", 10)
support_col <- rep("#4E79A7", 5)
expressions <- parse(file="pipeline/scripts/07_gwas/07_plot_gwas_circular.R")
for (expression in expressions) {
  if (is.call(expression) && identical(expression[[1]], as.name("<-")) &&
      as.character(expression[[2]]) %in% c("lengths_for", "init_circle", "draw_track"))
    eval(expression)
}
genome <- lengths_for("2023")
stopifnot(nrow(genome$density)==30L,
          genome$density[Chromosome==1 & BinStart==1000000, N_marker]==0L,
          genome$density[Chromosome==1 & BinStart==2000000, N_marker]==2L)

drawn <- new.env(parent=emptyenv())
drawn$points <- 0L
drawn$density_rects <- 0L
drawn$thresholds <- 0L
drawn$outlined <- 0L
drawn$background <- 0L
CELL_META <- list()
circos.clear <- function(...) invisible(NULL)
circos.par <- function(...) invisible(NULL)
circos.initialize <- function(...) invisible(NULL)
circos.text <- function(...) invisible(NULL)
circos.rect <- function(xleft, ybottom, xright, ytop, col, border, ...) {
  if (all(!is.na(border))) return(invisible(NULL))
  drawn$density_rects <- drawn$density_rects + length(xleft)
}
circos.points <- function(x, y, pch, col, cex, bg=NULL) {
  drawn$points <- drawn$points + length(x)
  if (pch==21) drawn$outlined <- drawn$outlined + length(x)
  else drawn$background <- drawn$background + length(x)
}
circos.lines <- function(...) drawn$thresholds <- drawn$thresholds + 1L
circos.trackPlotRegion <- function(..., panel.fun) {
  for (chr in 1:10) {
    CELL_META <<- list(sector.index=as.character(chr),
                      xlim=c(0, genome$chr$Length[chr]))
    panel.fun(NULL, NULL)
  }
}
init_circle(genome)
stopifnot(drawn$density_rects==30L)
z <- rbindlist(lapply(1:10, function(chr) data.table(
  Chromosome=chr, Position=seq(1, 100, length.out=100),
  P_value=c(rep(.5,99),1e-8))))
tested <- draw_track(z, "MLM", genome)
stopifnot(tested==1000L, drawn$points==1000L, drawn$thresholds==10L)
z[,LocationSupport:=0L]
z[Position==100,LocationSupport:=2L]
drawn$points <- drawn$outlined <- drawn$background <- 0L
draw_track(z, "YD_6500", genome, mode="support")
stopifnot(drawn$points==1000L, drawn$background==990L, drawn$outlined==10L)
cat("PASS: zero-density bins and all 1,000 association points are drawn\n")
