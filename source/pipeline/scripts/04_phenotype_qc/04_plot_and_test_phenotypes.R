#!/usr/bin/env Rscript
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1L) stop("Usage: Rscript 04_plot_and_test_phenotypes.R output_root")
if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Missing r-ggplot2 in the active R environment")
library(ggplot2)
root <- args[1]
fig_dir <- file.path(root, "figures")
table_dir <- file.path(root, "tables")
dir.create(fig_dir, recursive = TRUE, showWarnings = FALSE)
batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed = TRUE)[[1]]
selected_traits <- trimws(strsplit(Sys.getenv("GS_TRAITS", ""), ",", fixed = TRUE)[[1]])
selected_bases <- unique(sub("_[1-9][0-9]*$", "", selected_traits[nzchar(selected_traits)]))
observed <- setNames(lapply(batches, function(b) {
  read.delim(file.path(root, "processed", paste0(b, ".observed.tsv")),
             check.names = FALSE, stringsAsFactors = FALSE, na.strings = c("NA", ""))
}), batches)
trait_cols <- unique(unlist(lapply(observed, function(d)
  setdiff(grep("^[A-Za-z][A-Za-z0-9_]*$", names(d), value = TRUE), c("year", "batch", "site", "offspring_id", "female_id", "male_id", "source_file", "row_in_input")))))
if (length(selected_bases)) trait_cols <- trait_cols[
  sub("_[1-9][0-9]*$", "", trait_cols) %in% selected_bases]
traits <- unique(sub("_[1-9][0-9]*$", "", trait_cols))
miss <- read.delim(file.path(table_dir, "missingness_by_site_trait.tsv"))
miss <- miss[miss$trait_density %in% trait_cols, , drop = FALSE]
miss$batch <- factor(miss$batch, levels = batches)
miss$trait_density <- factor(miss$trait_density, levels = trait_cols)
style <- theme_bw(base_size = 12) +
  theme(axis.text = element_text(color = "#252525"), panel.grid.minor = element_blank(),
        strip.background = element_rect(fill = "#EFF2F3", color = "#D4D9DA"),
        strip.text = element_text(face = "bold"), plot.title = element_text(face = "bold"))
pdf_device <- "pdf"
save_pair <- function(p, stem, width, height) {
  ggsave(file.path(fig_dir, paste0(stem, ".pdf")), p,
         width = width, height = height, device = pdf_device)
  ggsave(file.path(fig_dir, paste0(stem, ".png")), p,
         width = width, height = height, dpi = 300, bg = "white")
}
fmt_p <- function(p) if (is.na(p)) "NA" else if (p < 0.001) format(p, digits = 2, scientific = TRUE) else sprintf("%.3f", p)
stars <- function(p) vapply(p, function(value) {
  if (is.na(value)) "NA" else if (value < 0.001) "***" else if (value < 0.01) "**" else if (value < 0.05) "*" else "ns"
}, character(1))
paired_p <- function(delta) {
  if (length(delta) < 3L) return(NA_real_)
  if (all(delta == 0)) return(1)
  tryCatch(suppressWarnings(wilcox.test(delta, mu = 0, exact = FALSE)$p.value),
           error = function(e) NA_real_)
}

# Only raw input's missingness is used; imputed values are never used for tests.
density_label <- function(x) ifelse(grepl("_[1-9][0-9]*$", x), sub(".*_", "", x), "unspecified")
miss$density <- density_label(as.character(miss$trait_density))
miss$trait <- sub("_[1-9][0-9]*$", "", as.character(miss$trait_density))
for (b in batches) {
  m <- miss[as.character(miss$batch) == b, , drop = FALSE]
  m$trait <- factor(m$trait, levels = traits)
  m$site <- factor(m$site, levels = unique(as.character(observed[[b]]$site)))
  m$label <- ifelse(m$missing_n == 0, "0", sprintf("%d\n%.1f%%", m$missing_n, 100 * m$missing_rate))
  p <- ggplot(m, aes(trait, site, fill = 100 * missing_rate)) +
    geom_tile(color = "white", linewidth = 0.7) +
    geom_text(aes(label = label), size = 3.3, lineheight = 0.9) +
    facet_wrap(~density, nrow = 1) +
    scale_fill_gradient(low = "#F3F7F8", high = "#B52332", name = "Missing (%)") +
    labs(title = paste("Raw phenotype missingness |", b), x = "Trait", y = "Site",
         caption = "Cells show missing count and percentage before imputation") +
    style + theme(axis.text.x = element_text(angle = 35, hjust = 1))
  save_pair(p, paste0("raw_missing_rate_", b), max(8, 0.75 * length(traits) * 2 + 3), 4.4)
}

# Paired density effect per batch/site/trait, using observed nonmissing pairs.
density_rows <- list()
for (b in batches) {
  d <- observed[[b]]
  for (site in unique(as.character(d$site))) {
    s <- d[d$site == site, , drop = FALSE]
    for (trait in traits) {
      candidate <- names(s)[sub("_[1-9][0-9]*$", "", names(s)) == trait & grepl("_[1-9][0-9]*$", names(s))]
      levels <- sort(unique(as.integer(sub(".*_", "", candidate))))
      if (length(levels) < 2L) next
      for (pair in combn(levels, 2L, simplify = FALSE)) {
        low <- paste0(trait, "_", pair[1]); high <- paste0(trait, "_", pair[2])
        delta <- s[[high]] - s[[low]]
        delta <- delta[is.finite(delta)]
        density_rows[[length(density_rows) + 1L]] <- data.frame(
          batch = b, site = site, trait = trait, low_density = pair[1], high_density = pair[2],
          n_paired_observed = length(delta),
          mean_high_minus_low = if (length(delta)) mean(delta) else NA_real_,
          median_high_minus_low = if (length(delta)) median(delta) else NA_real_,
          mean_6500_minus_5000 = if (identical(as.numeric(pair), c(5000, 6500)) && length(delta)) mean(delta) else NA_real_,
          median_6500_minus_5000 = if (identical(as.numeric(pair), c(5000, 6500)) && length(delta)) median(delta) else NA_real_,
          p_wilcoxon = paired_p(delta))
      }
    }
  }
}
density <- if (length(density_rows)) do.call(rbind, density_rows) else data.frame(batch=character(),site=character(),trait=character(),low_density=integer(),high_density=integer(),n_paired_observed=integer(),mean_high_minus_low=numeric(),median_high_minus_low=numeric(),mean_6500_minus_5000=numeric(),median_6500_minus_5000=numeric(),p_wilcoxon=numeric())
density$p_holm_within_batch <- rep(NA_real_, nrow(density))
for (b in batches) {
  ix <- which(density$batch == b & !is.na(density$p_wilcoxon))
  density$p_holm_within_batch[ix] <- p.adjust(density$p_wilcoxon[ix], method = "holm")
}
write.table(density, file.path(table_dir, "density_paired_wilcoxon_observed.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")

# Repeated measurements across sites; always match by offspring_id.
site_rows <- list(); global_rows <- list()
for (b in batches) {
  d <- observed[[b]]
  sites <- unique(as.character(d$site))
  if (length(sites) < 2L) next
  for (col in intersect(trait_cols, names(d))) {
    site_data <- lapply(sites, function(site) {
      sub <- d[d$site == site, c("offspring_id", col), drop = FALSE]
      names(sub)[2] <- site
      sub
    })
    wide <- Reduce(function(x, y) merge(x, y, by = "offspring_id", all = FALSE), site_data)
    complete <- wide[complete.cases(wide), , drop = FALSE]
    p_global <- NA_real_
    if (length(sites) >= 3L && nrow(complete) >= 3L) {
      p_global <- tryCatch(suppressWarnings(friedman.test(as.matrix(complete[, sites, drop = FALSE]))$p.value),
                           error = function(e) NA_real_)
    }
    global_rows[[length(global_rows) + 1L]] <- data.frame(
      batch = b, trait_density = col, n_complete_ids = nrow(complete),
      n_sites = length(sites), p_friedman = p_global)
    for (pair in combn(sites, 2, simplify = FALSE)) {
      aligned <- merge(site_data[[match(pair[1], sites)]], site_data[[match(pair[2], sites)]],
                       by = "offspring_id")
      delta <- aligned[[pair[2]]] - aligned[[pair[1]]]
      delta <- delta[is.finite(delta)]
      site_rows[[length(site_rows) + 1L]] <- data.frame(
        batch = b, trait_density = col, site_a = pair[1], site_b = pair[2],
        n_paired_observed = length(delta),
        mean_site_b_minus_a = if (length(delta)) mean(delta) else NA_real_,
        p_wilcoxon = paired_p(delta))
    }
  }
}
site_tests <- if (length(site_rows)) do.call(rbind, site_rows) else data.frame(
  batch=character(), trait_density=character(), site_a=character(), site_b=character(),
  n_paired_observed=integer(), mean_site_b_minus_a=numeric(), p_wilcoxon=numeric())
site_tests$p_holm_within_batch <- rep(NA_real_, nrow(site_tests))
site_tests$p_holm_within_trait_density <- rep(NA_real_, nrow(site_tests))
for (b in batches) {
  ix <- which(site_tests$batch == b & !is.na(site_tests$p_wilcoxon))
  site_tests$p_holm_within_batch[ix] <- p.adjust(site_tests$p_wilcoxon[ix], method = "holm")
  for (col in unique(site_tests$trait_density[site_tests$batch == b])) {
    ix2 <- which(site_tests$batch == b & site_tests$trait_density == col & !is.na(site_tests$p_wilcoxon))
    site_tests$p_holm_within_trait_density[ix2] <- p.adjust(site_tests$p_wilcoxon[ix2], method = "holm")
  }
}
write.table(site_tests, file.path(table_dir, "site_paired_wilcoxon_observed.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
global_tests <- if (length(global_rows)) do.call(rbind, global_rows) else data.frame(
  batch=character(), trait_density=character(), n_complete_ids=integer(),
  n_sites=integer(), p_friedman=numeric())
global_tests$p_holm_within_batch <- rep(NA_real_, nrow(global_tests))
for (b in batches) {
  ix <- which(global_tests$batch == b & !is.na(global_tests$p_friedman))
  global_tests$p_holm_within_batch[ix] <- p.adjust(global_tests$p_friedman[ix], "holm")
}
write.table(global_tests, file.path(table_dir, "site_friedman_observed.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")

palette <- c("5000" = "#246A91", "6500" = "#C05343")
site_palette <- c("PuC" = "#BA5148", "XuY" = "#198A79", "YaL" = "#2F6A98",
                  "YuL" = "#764C99", "AnY" = "#D08A40", "XiX" = "#468D7C")
unknown_sites <- setdiff(unique(unlist(lapply(observed, function(d) as.character(d$site)))), names(site_palette))
if (length(unknown_sites)) site_palette <- c(site_palette,
  setNames(grDevices::hcl.colors(length(unknown_sites), "Dark 3"), unknown_sites))
for (b in batches) {
  d <- observed[[b]]
  for (trait in traits) {
    cols <- intersect(trait_cols[sub("_[1-9][0-9]*$", "", trait_cols) == trait], names(d))
    density_levels <- unique(density_label(cols))
    plot_palette <- c(palette, setNames(grDevices::hcl.colors(length(setdiff(density_levels, names(palette))), "Dark 3"), setdiff(density_levels, names(palette))))
    if (!length(cols)) next
    chunks <- lapply(cols, function(cn) data.frame(
      site = as.character(d$site), density = density_label(cn), value = d[[cn]]))
    long <- do.call(rbind, chunks)
    long <- long[is.finite(long$value), , drop = FALSE]
    if (!nrow(long)) next
    long$site <- factor(long$site, levels = unique(as.character(d$site)))
    long$density <- factor(long$density, levels = density_levels)
    stats <- density[density$batch == b & density$trait == trait, , drop = FALSE]
    stats$site <- factor(stats$site, levels = levels(long$site))
    stats$label <- if (nrow(stats)) paste0(stats$high_density, "-", stats$low_density, ": ", stars(stats$p_holm_within_batch), "  p=", vapply(stats$p_holm_within_batch, fmt_p, character(1))) else character()
    ymax <- max(long$value); ymin <- min(long$value)
    stats$y <- ymax + (0.08 + 0.07 * (ave(seq_len(nrow(stats)), stats$site, FUN=seq_along) - 1)) * max(ymax - ymin, 1)
    box <- ggplot(long, aes(site, value, fill = density)) +
      geom_boxplot(width = 0.6, outlier.alpha = 0.18, outlier.size = 0.7,
                   position = position_dodge(width = 0.68)) +
      geom_text(data = stats, aes(site, y, label = label), inherit.aes = FALSE,
                size = 3.2, vjust = 0) +
      scale_fill_manual(values = plot_palette) +
      scale_y_continuous(expand = expansion(mult = c(0.04, 0.21))) +
      labs(title = paste(trait, "|", b), subtitle = "Observed trait values at each site",
           x = "Site", y = trait, fill = "Density",
           caption = "Labels: Holm-adjusted paired Wilcoxon p values within each batch; observed values only") + style
    save_pair(box, paste0("observed_density_box_", trait, "_", b), 9.5, 5.5)

    # Compare density distributions within each location.
    site_names <- levels(long$site)
    density_labels <- setNames(vapply(site_names, function(site) {
      row <- stats[as.character(stats$site) == site, , drop = FALSE]
      if (!nrow(row) || is.na(row$p_holm_within_batch[1]))
        return(paste0(site, " | paired test unavailable"))
      paste0(site, " | paired p=", fmt_p(row$p_holm_within_batch[1]),
             " ", stars(row$p_holm_within_batch[1]))
    }, character(1)), site_names)
    density_plot <- ggplot(long, aes(value, color = density, fill = density)) +
      geom_density(alpha = 0.16, linewidth = 0.9, na.rm = TRUE) +
      facet_wrap(~site, scales = "free_y", ncol = 2, labeller = as_labeller(density_labels)) +
      scale_color_manual(values = plot_palette) + scale_fill_manual(values = plot_palette) +
      labs(title = paste(trait, "distribution by density |", b),
           subtitle = "Paired Wilcoxon p values, Holm adjusted across traits and sites within batch",
           x = trait, y = "Density", color = "Plant density", fill = "Plant density") + style
    save_pair(density_plot, paste0("density_distribution_", trait, "_", b), 10, 7)

    # Compare sites within each density. Global repeated-measures p in facet label.
    global <- global_tests[global_tests$batch == b &
                           global_tests$trait_density %in% cols, ]
    titles <- setNames(paste0(density_levels, " | Friedman p=",
                             vapply(match(cols, global$trait_density),
                                    function(i) if (is.na(i)) "NA" else fmt_p(global$p_holm_within_batch[i]),
                                    character(1))), density_levels)
    compare <- ggplot(long, aes(value, color = site, fill = site)) +
      geom_density(alpha = 0.1, linewidth = 0.9, na.rm = TRUE) +
      facet_wrap(~density, ncol = 1, labeller = as_labeller(titles), scales = "free_y") +
      scale_color_manual(values = site_palette) + scale_fill_manual(values = site_palette) +
      labs(title = paste(trait, "distribution across sites |", b),
           subtitle = "Friedman test uses offspring IDs observed at every site",
           x = trait, y = "Density", color = "Site", fill = "Site",
           caption = "Pairwise site comparisons: site_paired_wilcoxon_observed.tsv; observed values only") + style
    save_pair(compare, paste0("site_distribution_", trait, "_", b), 10, 7.5)
  }
}
cat("[DONE] Raw missingness, paired tests, and observed phenotype distributions in ", root, "\n", sep = "")
