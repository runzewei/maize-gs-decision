#!/usr/bin/env Rscript
# Offspring-only smooth LD decay, following the earlier publication figure.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3L || length(args) > 4L) {
  stop("Usage: Rscript 02_plot_ld_decay.R ld_dir figures_dir max_dist_kb [r2_threshold]")
}
if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Install r-ggplot2 in vcf_merge")
ld_dir <- args[1]
figures_dir <- args[2]
max_kb <- as.numeric(args[3])
threshold <- if (length(args) == 4L) as.numeric(args[4]) else 0.25
if (!is.finite(max_kb) || max_kb <= 0 || !is.finite(threshold) || threshold < 0 || threshold > 1) {
  stop("Invalid max distance or r2 threshold")
}
dir.create(figures_dir, recursive = TRUE, showWarnings = FALSE)
batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed = TRUE)[[1]]
colors <- setNames(grDevices::hcl.colors(length(batches), "Dark 3"), batches)

read_one <- function(batch) {
  file <- file.path(ld_dir, paste0(batch, ".stat.gz"))
  d <- read.table(gzfile(file), header = TRUE, comment.char = "", check.names = FALSE,
                  stringsAsFactors = FALSE, fill = TRUE)
  if (ncol(d) < 3L || names(d)[1] != "#Dist") stop("Unexpected PopLDdecay header: ", file)
  r2_col <- grep("^Mean_r", names(d))
  if (length(r2_col) != 1L) stop("Missing Mean_r^2 column: ", file)
  count_col <- grep("^(NumberPairs|SumPairs)$", names(d))
  if (length(count_col) != 1L) stop("Missing NumberPairs column: ", file)
  dist_bp <- suppressWarnings(as.numeric(d[[1]]))
  r2 <- suppressWarnings(as.numeric(d[[r2_col]]))
  pairs <- suppressWarnings(as.numeric(d[[count_col]]))
  valid <- is.finite(dist_bp) & is.finite(r2) & is.finite(pairs) &
    dist_bp > 0 & dist_bp <= max_kb * 1000 & r2 >= 0 & r2 <= 1 & pairs > 0
  if (!any(valid)) stop("No valid LD records in ", file)
  bin <- floor((dist_bp[valid] - 1) / 10000)
  weighted_sum <- tapply(r2[valid] * pairs[valid], bin, sum)
  pair_sum <- tapply(pairs[valid], bin, sum)
  data.frame(Group = batch, Distance_kb = (as.numeric(names(weighted_sum)) + 0.5) * 10,
             R2 = as.numeric(weighted_sum / pair_sum), NumberPairs = as.numeric(pair_sum))
}
raw <- do.call(rbind, lapply(batches, read_one))
write.table(raw, file.path(ld_dir, "ld_decay_10kb.tsv"), sep = "\t", quote = FALSE, row.names = FALSE)

smooth_one <- function(batch) {
  d <- raw[raw$Group == batch, ]
  early <- d$NumberPairs[d$Distance_kb <= max_kb / 2]
  min_support <- max(30, 0.005 * median(early))
  d <- d[d$NumberPairs >= min_support, ]
  if (nrow(d) < 5L) stop("Too few supported LD bins for ", batch)
  d <- d[order(d$Distance_kb), ]
  fit <- smooth.spline(d$Distance_kb, d$R2, w = sqrt(d$NumberPairs), spar = 0.65)
  x <- seq(min(d$Distance_kb), max(d$Distance_kb), length.out = 500L)
  y <- predict(fit, x = x)$y
  # This monotone transformation is visual only; raw 10-kb data are saved above.
  data.frame(Group = batch, Distance_kb = x, R2 = cummin(pmax(0, pmin(1, y))),
             min_pairs_required = min_support, max_supported_kb = max(d$Distance_kb))
}
curves <- do.call(rbind, lapply(batches, smooth_one))
curves$Group <- factor(curves$Group, levels = batches)
write.table(curves, file.path(ld_dir, "ld_decay_plot_data_smooth.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)

library(ggplot2)
ld_theme <- theme_classic(base_size = 13) +
  theme(axis.title = element_text(face = "bold", color = "black"),
        axis.text = element_text(color = "black"),
        axis.line = element_line(linewidth = 0.65, color = "black"),
        axis.ticks = element_line(color = "black"),
        plot.title = element_text(face = "bold", hjust = 0.5),
        strip.background = element_rect(fill = "grey95", color = "black"),
        strip.text = element_text(face = "bold", color = "black"))
base_layers <- list(
  geom_hline(yintercept = threshold, linetype = "dashed", linewidth = 0.4, color = "grey50"),
  scale_x_continuous(limits = c(0, max_kb), breaks = pretty(c(0, max_kb), n = 6), expand = c(0, 0)),
  scale_y_continuous(limits = c(0, 0.7), breaks = seq(0, 0.7, by = 0.1), expand = c(0, 0)),
  labs(x = "Distance (kb)", y = expression(LD~italic(r)^2)), ld_theme
)
save_both <- function(p, stem, width, height) {
  pdf_device <- if (capabilities("cairo")) cairo_pdf else "pdf"
  ggsave(file.path(figures_dir, paste0(stem, ".pdf")), p,
         width = width, height = height, device = pdf_device)
  ggsave(file.path(figures_dir, paste0(stem, ".png")), p,
         width = width, height = height, dpi = 600, bg = "white")
}

p_facet <- ggplot(curves, aes(x = Distance_kb, y = R2)) + base_layers +
  geom_line(color = "#337EB8", linewidth = 0.9, lineend = "round") +
  facet_wrap(~ Group, nrow = 1) + theme(aspect.ratio = 1.05)
save_both(p_facet, "ld_decay_selected_batches", max(5, 4 * length(batches)), 4.8)

p_overlay <- ggplot(curves, aes(x = Distance_kb, y = R2, color = Group)) + base_layers +
  geom_line(linewidth = 0.85, lineend = "round") + scale_color_manual(values = colors) +
  theme(legend.position = c(0.80, 0.83), legend.title = element_blank())
save_both(p_overlay, "ld_decay_selected_batches_overlay", 7.2, 5.2)

for (batch in batches) {
  one <- curves[curves$Group == batch, ]
  p <- ggplot(one, aes(x = Distance_kb, y = R2)) + base_layers +
    geom_line(color = "#337EB8", linewidth = 0.9, lineend = "round") + labs(title = batch)
  save_both(p, paste0("ld_decay_", batch), 5, 5)
}
cat("[DONE] Smooth LD plots with r2 threshold", threshold, "\n")
