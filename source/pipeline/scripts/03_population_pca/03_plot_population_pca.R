#!/usr/bin/env Rscript
# Exploratory PCA of the selected training and prediction genotypes.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 5L) stop("Usage: Rscript 03_plot_population_pca.R eigenvec eigenval metadata figures tables")
if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Missing r-ggplot2 in the active R environment")
library(ggplot2)
fig_dir <- args[4]
table_dir <- args[5]
dir.create(fig_dir, recursive = TRUE, showWarnings = FALSE)
dir.create(table_dir, recursive = TRUE, showWarnings = FALSE)
scores <- read.table(args[1], header = TRUE, check.names = FALSE, comment.char = "", stringsAsFactors = FALSE)
names(scores)[1] <- sub("^#", "", names(scores)[1])
if (!all(c("IID", "PC1", "PC2") %in% names(scores))) stop("Unexpected PLINK eigenvec format")
pcs <- grep("^PC[0-9]+$", names(scores), value = TRUE)
pcs <- pcs[order(as.integer(sub("PC", "", pcs)))]
scores[pcs] <- lapply(scores[pcs], as.numeric)
eig <- scan(args[2], quiet = TRUE)
if (length(eig) < 2L || length(eig) != length(pcs)) stop("Eigenvalue count does not match PCs")
meta <- read.delim(args[3], stringsAsFactors = FALSE, check.names = FALSE)
if (!all(c("sample_id", "original_id", "batch", "role") %in% names(meta))) stop("Invalid metadata")
if (anyDuplicated(meta$sample_id) || anyDuplicated(scores$IID)) stop("Duplicate PCA sample ID")
idx <- match(scores$IID, meta$sample_id)
if (nrow(scores) != nrow(meta) || anyNA(idx)) stop("PCA scores and VCF metadata disagree")
dat <- cbind(scores, meta[idx, c("original_id", "batch", "role")])
batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed = TRUE)[[1]]
batches <- batches[batches %in% dat$batch]
dat$batch <- factor(dat$batch, levels = batches)
if (anyNA(dat$batch)) stop("Unrecognized batch in PCA scores")
write.table(dat, file.path(table_dir, "PCA_scores_with_metadata.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
summary <- as.data.frame(table(dat$batch), stringsAsFactors = FALSE)
names(summary) <- c("batch", "n_samples")
write.table(summary, file.path(table_dir, "PCA_group_summary.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)

palette <- setNames(grDevices::hcl.colors(length(batches), "Dark 3"), batches)
plot_theme <- theme_bw(base_size = 12) +
  theme(panel.grid.minor = element_blank(), panel.grid.major = element_line(color = "grey92"),
        strip.background = element_rect(fill = "grey95"), strip.text = element_text(face = "bold"),
        axis.text = element_text(color = "black"), plot.title = element_text(face = "bold"))
pdf_device <- if (capabilities("cairo")) cairo_pdf else "pdf"
save_plot <- function(p, name, width, height) {
  ggsave(file.path(fig_dir, paste0(name, ".pdf")), p, width = width, height = height,
         device = pdf_device)
  ggsave(file.path(fig_dir, paste0(name, ".png")), p, width = width, height = height,
         dpi = 600, bg = "white")
}
set.seed(20260930)
plot_dat <- dat[sample(seq_len(nrow(dat))), ]
p_overview <- ggplot(plot_dat, aes(PC1, PC2, color = batch)) +
  geom_point(shape = 16, size = 1.5, alpha = 0.7) +
  scale_color_manual(values = palette, drop = FALSE) + coord_equal() +
  labs(title = "Population structure across genotype batches", x = "PC1", y = "PC2",
       color = "Batch", subtitle = sprintf("%d offspring; LD-pruned common SNPs", nrow(dat))) + plot_theme
save_plot(p_overview, "Figure_01_PCA_overview", 7, 5.7)

background <- do.call(rbind, lapply(batches, function(b) {
  x <- dat
  x$highlight <- b
  x
}))
foreground <- background[as.character(background$batch) == background$highlight, ]
background$highlight <- factor(background$highlight, levels = batches)
foreground$highlight <- factor(foreground$highlight, levels = batches)
p_highlight <- ggplot() +
  geom_point(data = background, aes(PC1, PC2), size = 0.7, color = "grey82", alpha = 0.65) +
  geom_point(data = foreground, aes(PC1, PC2, color = batch), size = 1.4, alpha = 0.85) +
  facet_wrap(~ highlight, nrow = 1) + scale_color_manual(values = palette, guide = "none") +
  coord_equal() + labs(title = "Genetic-space coverage by batch", x = "PC1", y = "PC2") + plot_theme
save_plot(p_highlight, "Figure_02_PCA_batch_highlight", 10, 4.2)

box_data <- rbind(data.frame(batch = dat$batch, PC = "PC1", value = dat$PC1),
                  data.frame(batch = dat$batch, PC = "PC2", value = dat$PC2))
p_box <- ggplot(box_data, aes(batch, value, fill = batch)) +
  geom_boxplot(width = 0.56, linewidth = 0.45, outlier.size = 0.6) +
  facet_wrap(~ PC, scales = "free_y", nrow = 1) + scale_fill_manual(values = palette, guide = "none") +
  labs(title = "PC scores by batch", x = "Batch", y = "PC score") + plot_theme
save_plot(p_box, "Figure_03_PCA_PC_distribution", 8, 4)

scree <- data.frame(PC = seq_along(eig), eigenvalue = eig)
write.table(scree, file.path(table_dir, "PCA_eigenvalues.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
p_scree <- ggplot(scree, aes(PC, eigenvalue)) + geom_col(fill = "#26828D", width = 0.75) +
  scale_x_continuous(breaks = pretty(scree$PC, n = 10)) +
  labs(title = "PCA scree plot", x = "Principal component", y = "Eigenvalue") + plot_theme
save_plot(p_scree, "Figure_04_PCA_scree", 7, 4.5)

# Between-batch fraction of score variance per PC: descriptive, not a causal effect.
eta2 <- vapply(pcs, function(pc) {
  x <- dat[[pc]]
  grand <- mean(x)
  total <- sum((x - grand)^2)
  if (total == 0) return(NA_real_)
  means <- tapply(x, dat$batch, mean)
  counts <- table(dat$batch)
  sum(counts * (means - grand)^2) / total
}, numeric(1))
batch_effect <- data.frame(PC = seq_along(eta2), eta2 = eta2)
write.table(batch_effect, file.path(table_dir, "PCA_PC_batch_effect.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
p_effect <- ggplot(batch_effect, aes(PC, eta2)) + geom_col(fill = "#E27A54", width = 0.75) +
  scale_y_continuous(limits = c(0, 1)) +
  labs(title = "Batch separation along principal components", x = "Principal component",
       y = expression("Between-batch fraction (" * eta^2 * ")")) + plot_theme
save_plot(p_effect, "Figure_05_PCA_batch_effect", 7, 4.5)

# K-nearest-neighbor mixing in the first 10 PCs, using standardized PC coordinates.
k <- min(20L, nrow(dat) - 1L)
x <- as.matrix(dat[pcs[seq_len(min(10L, length(pcs)))]])
sds <- apply(x, 2, sd)
x <- scale(x[, is.finite(sds) & sds > 0, drop = FALSE])
if (ncol(x) < 2L) stop("Too few variable PCs for neighbor mixing")
distances <- as.matrix(dist(x))
diag(distances) <- Inf
labels <- as.character(dat$batch)
same <- vapply(seq_len(nrow(dat)), function(i) {
  ix <- order(distances[i, ], decreasing = FALSE)[seq_len(k)]
  mean(labels[ix] == labels[i])
}, numeric(1))
knn <- data.frame(sample_id = dat$IID, batch = labels, same_batch_fraction = same)
write.table(knn, file.path(table_dir, "PCA_KNN_mixing_by_sample.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
knn_summary <- aggregate(same_batch_fraction ~ batch, data = knn, FUN = mean)
write.table(knn_summary, file.path(table_dir, "PCA_KNN_mixing_by_batch.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
cat("[DONE] PCA figures and population summaries in", fig_dir, "\n")
