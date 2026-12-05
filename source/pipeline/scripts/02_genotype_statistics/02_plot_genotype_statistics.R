#!/usr/bin/env Rscript
# Offspring-only boxplots styled after the original three-batch figure.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2L) stop("Usage: Rscript 02_plot_genotype_statistics.R tables_dir figures_dir")
if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Install r-ggplot2 in vcf_merge")
tables_dir <- args[1]
figures_dir <- args[2]
dir.create(figures_dir, recursive = TRUE, showWarnings = FALSE)
batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed = TRUE)[[1]]
metric_names <- c("MR", "MAF", "PIC", "Div")
metric_colors <- c(MR = "#8E8E8E", MAF = "#009E73", PIC = "#56B4E9", Div = "#E69F00")
markers <- setNames(lapply(batches, function(b) {
  path <- file.path(tables_dir, paste0(b, ".markers.tsv"))
  d <- read.delim(path, check.names = FALSE)
  if (nrow(d) < 1L || !all(metric_names %in% names(d))) stop("Invalid marker table: ", path)
  d
}), batches)
samples <- setNames(lapply(batches, function(b) {
  read.delim(file.path(tables_dir, paste0(b, ".samples.tsv")))
}), batches)

plot_data <- do.call(rbind, lapply(batches, function(b) {
  measured <- data.frame(Group = b,
             Metric = rep(metric_names, each = nrow(markers[[b]])),
             Value = unlist(markers[[b]][metric_names], use.names = FALSE))
  total <- unique(samples[[b]]$n_markers)
  if (length(total) != 1L || is.na(total) || total < nrow(markers[[b]])) stop("Inconsistent MR denominator: ", b)
  skipped <- total - nrow(markers[[b]])
  if (skipped > 0) measured <- rbind(measured, data.frame(Group = b, Metric = "MR", Value = rep(1, skipped)))
  measured
}))
plot_data$Group <- factor(plot_data$Group, levels = batches)
plot_data$Metric <- factor(plot_data$Metric, levels = metric_names)

library(ggplot2)
p <- ggplot(plot_data, aes(x = Group, y = Value, fill = Metric)) +
  geom_boxplot(width = 0.62, linewidth = 0.55, outlier.size = 0.25,
               outlier.stroke = 0.15, outlier.alpha = 0.45, color = "black") +
  geom_blank(data = data.frame(Group = factor(batches[1], levels = batches),
                               Metric = factor("MR", levels = metric_names), Value = c(0, 1))) +
  facet_wrap(~ Metric, nrow = 1, scales = "free_y") +
  scale_fill_manual(values = metric_colors, guide = "none") +
  scale_y_continuous(
                     expand = expansion(mult = c(0.02, 0.04))) +
  labs(x = NULL, y = "Value", title = "SNP statistics after stage 01 (common filtered SNPs)",
       caption = "MR includes fully missing biallelic GT sites. Each panel has its own y scale.") +
  theme_bw(base_size = 15) +
  theme(axis.title = element_text(face = "bold", color = "black"),
        axis.text = element_text(color = "black"),
        axis.ticks = element_line(color = "black"),
        panel.border = element_rect(color = "black", fill = NA, linewidth = 0.75),
        panel.grid.major = element_line(color = "grey90", linewidth = 0.35),
        panel.grid.minor = element_blank(),
        strip.background = element_rect(fill = "grey95", color = "black", linewidth = 0.75),
        strip.text = element_text(face = "bold", size = 17, color = "black"),
        plot.margin = margin(8, 8, 8, 8))
base <- file.path(figures_dir, "marker_metric_distributions")
pdf_device <- if (capabilities("cairo")) cairo_pdf else "pdf"
ggsave(paste0(base, ".pdf"), p, width = max(5, 3.5 * length(batches)), height = 4.3, device = pdf_device)
ggsave(paste0(base, ".png"), p, width = max(5, 3.5 * length(batches)), height = 4.3, dpi = 600, bg = "white")

summary <- do.call(rbind, lapply(batches, function(b) {
  x <- markers[[b]]
  y <- samples[[b]]
  mr <- plot_data$Value[plot_data$Group == b & plot_data$Metric == "MR"]
  data.frame(batch = b, n_markers_for_MR = length(mr), n_markers_MR_positive = sum(mr > 0),
             n_markers_all_missing = sum(mr == 1), max_marker_MR = max(mr), mean_MR_all_GT_sites = mean(mr), n_samples = nrow(y), n_markers = nrow(x),
             mean_marker_MR = mean(x$MR), mean_sample_MR = mean(y$MR),
             mean_MAF = mean(x$MAF), mean_PIC = mean(x$PIC), mean_Div = mean(x$Div),
             monomorphic_markers = sum(x$MAF == 0))
}))
write.table(summary, file.path(tables_dir, "batch_metric_summary.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
cat("[DONE] Offspring-only SNP boxplots:", base, "\n")
