#!/usr/bin/env Rscript
# Exercise stage 04 plotting with a high-density target and its low-density companion.
set.seed(42)
root <- tempfile("phenotype_density_")
dir.create(file.path(root, "processed"), recursive=TRUE)
dir.create(file.path(root, "tables"))
sites <- c("PuC", "XuY", "YaL", "YuL")
d <- do.call(rbind, lapply(sites, function(site) {
  low <- rnorm(24, mean=4.9, sd=.18)
  data.frame(site=site, offspring_id=paste0("hybrid_", seq_along(low)),
             ED_5000=low, ED_6500=low-.25+rnorm(length(low), sd=.07))
}))
write.table(d, file.path(root,"processed","2023.observed.tsv"),
            sep="\t", quote=FALSE, row.names=FALSE)
missing <- expand.grid(batch="2023", site=sites,
                       trait_density=c("ED_5000","ED_6500"), stringsAsFactors=FALSE)
missing$n_rows <- 24L
missing$missing_n <- 0L
missing$missing_rate <- 0
write.table(missing, file.path(root,"tables","missingness_by_site_trait.tsv"),
            sep="\t", quote=FALSE, row.names=FALSE)
output <- suppressWarnings(system2("Rscript",
  c("pipeline/scripts/04_phenotype_qc/04_plot_and_test_phenotypes.R", root),
  env=c("GS_BATCHES=2023", "GS_TRAITS=ED_6500"), stdout=TRUE, stderr=TRUE))
if (!is.null(attr(output,"status")) && attr(output,"status") != 0L) stop(paste(output,collapse="\n"))
paired <- read.delim(file.path(root,"tables","density_paired_wilcoxon_observed.tsv"))
stopifnot(nrow(paired)==4L, all(paired$n_paired_observed==24L),
          all(is.finite(paired$p_holm_within_batch)))
picture <- file.path(root,"figures","density_distribution_ED_2023.png")
stopifnot(file.exists(picture), file.info(picture)$size > 10000)
# A prediction batch with no measured 5000 column must still render without NA facets.
single <- d[,c("site","offspring_id","ED_6500")]
write.table(single, file.path(root,"processed","2023.observed.tsv"),
            sep="\t", quote=FALSE, row.names=FALSE)
missing <- missing[missing$trait_density=="ED_6500",]
write.table(missing, file.path(root,"tables","missingness_by_site_trait.tsv"),
            sep="\t", quote=FALSE, row.names=FALSE)
output <- suppressWarnings(system2("Rscript",
  c("pipeline/scripts/04_phenotype_qc/04_plot_and_test_phenotypes.R", root),
  env=c("GS_BATCHES=2023", "GS_TRAITS=ED_6500"), stdout=TRUE, stderr=TRUE))
if (!is.null(attr(output,"status")) && attr(output,"status") != 0L) stop(paste(output,collapse="\n"))
stopifnot(file.exists(picture), file.info(picture)$size > 10000)
# Custom fields without a density suffix must also produce nonempty plots.
d$TKW <- d$ED_6500 * 7
d$Flowering_days <- d$ED_5000 * 3 + 50
d$ASI_7500 <- d$ED_6500 * 0.5
write.table(d, file.path(root,"processed","2023.observed.tsv"), sep="\t", quote=FALSE, row.names=FALSE)
missing <- expand.grid(batch="2023", site=sites, trait_density=c("TKW","Flowering_days","ASI_7500"), stringsAsFactors=FALSE)
missing$n_rows <- 24L; missing$missing_n <- 0L; missing$missing_rate <- 0
write.table(missing, file.path(root,"tables","missingness_by_site_trait.tsv"), sep="\t", quote=FALSE, row.names=FALSE)
output <- suppressWarnings(system2("Rscript", c("pipeline/scripts/04_phenotype_qc/04_plot_and_test_phenotypes.R", root),
  env=c("GS_BATCHES=2023", "GS_TRAITS=TKW,Flowering_days,ASI_7500"), stdout=TRUE, stderr=TRUE))
if (!is.null(attr(output,"status")) && attr(output,"status") != 0L) stop(paste(output,collapse="\n"))
for (trait in c("TKW","Flowering_days","ASI")) {
  picture <- file.path(root,"figures",paste0("density_distribution_",trait,"_2023.png"))
  stopifnot(file.exists(picture), file.info(picture)$size > 10000)
}
unlink(root,recursive=TRUE)
cat("PASS: selected ED_6500 retains ED_5000; single-density input remains drawable\n")
