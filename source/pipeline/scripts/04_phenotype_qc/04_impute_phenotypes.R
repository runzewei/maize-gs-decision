#!/usr/bin/env Rscript
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 5L) stop("Usage: Rscript 04_impute_phenotypes.R input_root output_root ntree maxiter input_file")
if (!requireNamespace("missForest", quietly = TRUE)) {
  stop("R package missForest missing. Install once: conda install -n vcf_merge -c conda-forge r-missforest")
}
in_root <- args[1]
out_root <- args[2]
ntree <- as.integer(args[3])
maxiter <- as.integer(args[4])
if (is.na(ntree) || ntree < 10 || is.na(maxiter) || maxiter < 1) stop("Invalid ntree or maxiter")
input_file <- args[5]
if (!input_file %in% c("phenotype_raw.tsv", "phenotype.tsv")) stop("Unexpected input filename")
batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed = TRUE)[[1]]
selected_traits <- trimws(strsplit(Sys.getenv("GS_TRAITS", ""), ",", fixed = TRUE)[[1]])
selected_bases <- unique(sub("_[1-9][0-9]*$", "", selected_traits[nzchar(selected_traits)]))
for (folder in c("processed", "tables")) dir.create(file.path(out_root, folder), recursive = TRUE, showWarnings = FALSE)

imputation_summary <- list()
missing_summary <- list()
error_summary <- list()
parent_status <- list()
parent_conflicts <- list()
non_numeric_values <- list()
non_numeric_path <- file.path(out_root, "tables", "non_numeric_phenotype_values.tsv")
empty_non_numeric <- data.frame(batch = character(), site = character(),
  offspring_id = character(), source_file = character(), row_in_input = integer(),
  trait_density = character(), raw_value = character(), classification = character())
write.table(empty_non_numeric, non_numeric_path, sep = "\t", quote = TRUE, row.names = FALSE)
for (batch in batches) {
  file <- file.path(in_root, batch, input_file)
  raw <- read.delim(file, check.names = FALSE, stringsAsFactors = FALSE,
                    na.strings = c("", "NA", "NaN", "nan"), quote = "")
  required <- c("year", "batch", "site", "offspring_id", "female_id", "male_id")
  if (!all(required %in% names(raw))) stop("Missing key columns in ", file, ": ", paste(setdiff(required, names(raw)), collapse = ", "))
  present <- setdiff(grep("^[A-Za-z][A-Za-z0-9_]*$", names(raw), value = TRUE), c(required, "source_file", "row_in_input"))
  # Stage 04 compares planting densities, even when only _6500 is a prediction target.
  if (length(selected_bases)) present <- present[
    sub("_[1-9][0-9]*$", "", present) %in% selected_bases]
  if (!length(present)) stop("No expected phenotype columns in ", file)
  raw <- raw[, unique(c(required, "source_file", present)[c(required, "source_file", present) %in% names(raw)]), drop = FALSE]
  if (!nrow(raw) || anyNA(raw$site) || anyNA(raw$offspring_id)) stop("Missing site or offspring ID in ", file)
  if (any(as.character(raw$batch) != batch)) stop("Batch labels do not match directory: ", file)
  key <- paste(raw$site, raw$offspring_id, sep = "\r")
  if (anyDuplicated(key)) stop("Duplicate site + offspring_id in ", file,
                               "; inspect duplicate raw records before paired tests and imputation")
  parents <- paste(trimws(as.character(raw$female_id)),
                   trimws(as.character(raw$male_id)), sep = "\r")
  parent_sets <- split(parents, raw$offspring_id)
  pair_counts <- vapply(parent_sets, function(x) length(unique(x)), integer(1))
  parent_status[[length(parent_status) + 1L]] <- data.frame(
    batch = batch, offspring_id = names(pair_counts),
    parent_pair_count = unname(pair_counts),
    parent_consistent = unname(pair_counts) == 1L)
  conflict_ids <- names(pair_counts)[pair_counts > 1L]
  if (length(conflict_ids)) {
    parent_conflicts[[length(parent_conflicts) + 1L]] <- raw[
      as.character(raw$offspring_id) %in% conflict_ids, required, drop = FALSE]
    warning("Found ", length(conflict_ids), " offspring IDs with conflicting parent records in ",
            file, ". Original parent IDs preserved; see tables/parent_conflicts.tsv")
  }
  for (cn in present) {
    literal <- trimws(as.character(raw[[cn]]))
    missing_token <- !is.na(literal) & tolower(literal) %in% c(
      "", "-", "--", ".", "/", "na", "n/a", "nan", "null", "none", "未测", "缺失", "无")
    # Accept standard comma thousands separators without changing the original input.
    thousands <- !is.na(literal) & grepl("^[+-]?[0-9]{1,3}(,[0-9]{3})+(\\.[0-9]+)?$", literal)
    literal[thousands] <- gsub(",", "", literal[thousands], fixed = TRUE)
    literal[missing_token] <- NA_character_
    numeric_value <- suppressWarnings(as.numeric(literal))
    bad <- which(!is.na(literal) & !is.finite(numeric_value))
    marked <- which(missing_token | seq_along(literal) %in% bad)
    if (length(marked)) {
      non_numeric_values[[length(non_numeric_values) + 1L]] <- data.frame(
        batch = batch, site = as.character(raw$site[marked]),
        offspring_id = as.character(raw$offspring_id[marked]),
        source_file = if ("source_file" %in% names(raw)) as.character(raw$source_file[marked]) else "",
        row_in_input = marked + 1L, trait_density = cn,
        raw_value = as.character(raw[[cn]][marked]),
        classification = ifelse(marked %in% bad, "unrecognized_text", "missing_token"))
    }
    numeric_value[bad] <- NA_real_
    raw[[cn]] <- numeric_value
  }
  audit <- if (length(non_numeric_values)) do.call(rbind, non_numeric_values) else empty_non_numeric
  write.table(audit, non_numeric_path, sep = "\t", quote = TRUE, row.names = FALSE, na = "")
  if (nrow(audit)) {
    cat(sprintf("[INFO] %s: %d explicit missing tokens, %d unrecognized values; see %s\n",
      batch, sum(audit$batch == batch & audit$classification == "missing_token"),
      sum(audit$batch == batch & audit$classification == "unrecognized_text"), non_numeric_path))
  }
  observed <- raw
  filled <- raw
  flags <- raw[, required, drop = FALSE]
  for (cn in present) flags[[cn]] <- as.integer(is.na(raw[[cn]]))
  for (site in unique(as.character(raw$site))) {
    indices <- which(as.character(raw$site) == site)
    if (length(indices) < 3L) stop("Too few samples in ", batch, " / ", site)
    site_data <- raw[indices, present, drop = FALSE]
    impute_cols <- present[colSums(!is.na(site_data)) > 0]
    all_missing <- setdiff(present, impute_cols)
    missing_n <- sum(is.na(site_data[impute_cols]))
    elapsed <- 0
    oob <- setNames(rep(NA_real_, length(impute_cols)), impute_cols)
    if (missing_n && length(impute_cols) >= 2L) {
      set.seed(42L + match(batch, batches) * 100L + match(site, unique(as.character(raw$site))))
      begin <- proc.time()[["elapsed"]]
      result <- missForest::missForest(xmis = site_data[impute_cols], ntree = ntree,
                                       maxiter = maxiter, variablewise = TRUE, parallelize = "no")
      elapsed <- proc.time()[["elapsed"]] - begin
      imputed <- as.data.frame(result$ximp)
      for (cn in impute_cols) {
        missing_rows <- is.na(site_data[[cn]])
        if (any(missing_rows)) filled[indices[missing_rows], cn] <- imputed[missing_rows, cn]
      }
      errors <- as.numeric(result$OOBerror)
      if (length(errors) == length(impute_cols)) oob[] <- errors
    } else if (missing_n) {
      warning("Cannot use missForest with only one available trait; leaving missing values: ", batch, "/", site)
    }
    imputation_summary[[length(imputation_summary) + 1L]] <- data.frame(
      batch = batch, site = site, n_rows = length(indices), n_traits = length(present),
      n_cells_missing_before = sum(is.na(site_data)),
      n_cells_missing_after = sum(is.na(filled[indices, present, drop = FALSE])),
      all_missing_columns = paste(all_missing, collapse = ";"),
      elapsed_seconds = round(elapsed, 2), stringsAsFactors = FALSE)
    for (cn in present) {
      miss <- sum(is.na(site_data[[cn]]))
      missing_summary[[length(missing_summary) + 1L]] <- data.frame(
        batch = batch, site = site, trait_density = cn, n_rows = length(indices),
        missing_n = miss, missing_rate = miss / length(indices))
      error_summary[[length(error_summary) + 1L]] <- data.frame(
        batch = batch, site = site, trait_density = cn,
        OOB_estimate = if (cn %in% names(oob)) unname(oob[[cn]]) else NA_real_)
    }
    cat(sprintf("[INFO] %s / %s: %d rows, %d missing cells, %.1f seconds\n",
                batch, site, length(indices), sum(is.na(site_data)), elapsed))
  }
  if (any(vapply(present, function(cn) any(filled[[cn]][!is.na(observed[[cn]])] != observed[[cn]][!is.na(observed[[cn]])]), logical(1)))) {
    stop("Observed phenotype changed in ", batch)
  }
  write.table(observed, file.path(out_root, "processed", paste0(batch, ".observed.tsv")),
              sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
  write.table(filled, file.path(out_root, "processed", paste0(batch, ".imputed.tsv")),
              sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
  write.table(flags, file.path(out_root, "processed", paste0(batch, ".missing_mask.tsv")),
              sep = "\t", quote = FALSE, row.names = FALSE)
}
for (entry in list(list(imputation_summary, "imputation_summary.tsv"),
                   list(missing_summary, "missingness_by_site_trait.tsv"),
                   list(error_summary, "imputation_OOB_by_site_trait.tsv"))) {
  write.table(do.call(rbind, entry[[1]]), file.path(out_root, "tables", entry[[2]]),
              sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
}
write.table(do.call(rbind, parent_status), file.path(out_root, "tables", "parent_link_status.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
conflicts <- if (length(parent_conflicts)) do.call(rbind, parent_conflicts) else
  data.frame(year = character(), batch = character(), site = character(),
             offspring_id = character(), female_id = character(), male_id = character())
write.table(conflicts, file.path(out_root, "tables", "parent_conflicts.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
writeLines(input_file, file.path(out_root, "tables", "phenotype_source.txt"))
cat("[DONE] Observed, imputed, and original-missingness tables written to ", out_root, "\n", sep = "")
