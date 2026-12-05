#!/usr/bin/env Rscript
suppressPackageStartupMessages(library(data.table))
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2L) stop("Usage: Rscript 07_run_gapit.R PROJECT_ROOT BATCH")
root <- normalizePath(args[1], mustWork = TRUE)
batch <- args[2]
selected_batches <- strsplit(Sys.getenv("GS_BATCHES", "2023,2024_v1,2024_v2"), ",", fixed=TRUE)[[1]]
if (!batch %in% selected_batches) stop("Unknown or unselected batch: ", batch)
sites <- sub("\\.tsv$", "", sub("^Y_", "", list.files(file.path(root,"results","07_gwas","input",batch), pattern="^Y_.*\\.tsv$")))
if (!length(sites)) stop("No prepared phenotype site tables for ", batch)
models <- trimws(strsplit(Sys.getenv("MODELS", "MLM,FarmCPU,Blink"), ",", fixed=TRUE)[[1]])
if (!length(models) || any(!models %in% c("MLM", "FarmCPU", "Blink"))) stop("MODELS must use MLM,FarmCPU,Blink")
traits <- strsplit(Sys.getenv("GS_TRAITS", "YD_5000,YD_6500,PH_5000,PH_6500,EH_5000,EH_6500"), ",", fixed=TRUE)[[1]]
min_n <- as.integer(Sys.getenv("MIN_N", "30"))
pca_total <- as.integer(Sys.getenv("PCA_TOTAL", "3"))
force <- Sys.getenv("FORCE", "0") == "1"
plot_model <- Sys.getenv("MANHATTAN_MODEL", "FarmCPU")
native_plots <- Sys.getenv("GAPIT_NATIVE_PLOTS", "0") == "1"
if (is.na(min_n) || min_n < 10 || is.na(pca_total) || pca_total < 0) stop("Invalid MIN_N or PCA_TOTAL")
base <- file.path(root, "results", "07_gwas")
input <- file.path(base, "input", batch)
out <- file.path(base, "associations", batch)
dir.create(out, recursive=TRUE, showWarnings=FALSE)

source_file <- Sys.getenv("GAPIT_SOURCE", "")
if (nzchar(source_file)) {
  if (!file.exists(source_file)) stop("GAPIT_SOURCE does not exist: ", source_file)
  source(source_file, encoding="UTF-8", local=.GlobalEnv)
  if (!exists("GAPIT", mode="function")) stop("GAPIT function absent in GAPIT_SOURCE")
  gapit_fn <- get("GAPIT", mode="function")
} else if (requireNamespace("GAPIT", quietly=TRUE)) {
  gapit_fn <- getExportedValue("GAPIT", "GAPIT")
} else {
  stop("GAPIT is unavailable: install the R package in this environment or set GAPIT_SOURCE=/path/to/gapit_functions.txt")
}

gd <- fread(file.path(input, "GD.tsv"), data.table=FALSE, check.names=FALSE)
gm <- fread(file.path(input, "GM.tsv"), data.table=FALSE, check.names=FALSE)
if (!identical(names(gd)[-1], as.character(gm$SNP)) || anyDuplicated(gd$Taxa) ||
    anyDuplicated(gm$SNP) || !identical(names(gm), c("SNP", "Chromosome", "Position"))) {
  stop("GAPIT GD/GM sample or marker mapping failed")
}
if (any(!as.character(gm$Chromosome) %in% as.character(1:10))) stop("GM chromosome outside 1–10")
if (!identical(names(gd)[1], "Taxa")) stop("GD first column must be Taxa")
cat("[INFO] ",batch, ": ", nrow(gd), " taxa × ", nrow(gm), " markers\n", sep="")

pick_column <- function(df, aliases) {
  key <- tolower(gsub("[^A-Za-z0-9]", "", names(df)))
  wanted <- tolower(gsub("[^A-Za-z0-9]", "", aliases))
  found <- match(wanted, key)
  found <- found[!is.na(found)]
  if (length(found)) names(df)[found[1]] else NA_character_
}

standardize <- function(gwas, gm) {
  if (is.null(gwas)) stop("GAPIT returned NULL GWAS")
  raw <- as.data.frame(gwas, stringsAsFactors=FALSE)
  if (!nrow(raw)) stop("GAPIT returned zero GWAS rows")
  snp <- pick_column(raw, c("SNP", "Marker"))
  pv <- pick_column(raw, c("P.value", "Pvalue", "P_value", "P"))
  if (is.na(snp) || is.na(pv)) stop("GAPIT output lacks SNP or P.value: ", paste(names(raw),collapse=","))
  id <- as.character(raw[[snp]])
  if (anyDuplicated(id)) stop("Duplicate SNP rows in GAPIT GWAS output")
  map <- match(id, as.character(gm$SNP))
  if (anyNA(map)) stop("GAPIT returned unknown SNP ID; first: ", id[which(is.na(map))[1]])
  p <- suppressWarnings(as.numeric(raw[[pv]]))
  if (any(!is.finite(p) | p < 0 | p > 1)) stop("GAPIT returned invalid P values")
  p[p == 0] <- .Machine$double.xmin
  data.frame(SNP=id, Chromosome=gm$Chromosome[map],
             Position=gm$Position[map], P_value=p)
}

manifest <- list()
k <- 0L
for (site in sites) {
  y <- fread(file.path(input, paste0("Y_", site, ".tsv")), data.table=FALSE,
             check.names=FALSE, na.strings=c("NA", ""))
  if (anyDuplicated(y$Taxa) || any(!y$Taxa %in% gd$Taxa)) stop("Duplicate/unmatched Taxa: ",batch,"/",site)
  for (trait in traits) for (model in models) {
    dest <- file.path(out, site, trait, paste0(model, ".tsv"))
    dir.create(dirname(dest), recursive=TRUE, showWarnings=FALSE)
    status <- "ok"
    message <- ""
    n <- if (trait %in% names(y)) sum(!is.na(y[[trait]])) else 0L
    if (n < min_n) {
      status <- "insufficient_n"
    } else if (length(unique(na.omit(y[[trait]]))) < 2L) {
      status <- "zero_variance"
    } else if (!force && file.exists(dest) && file.size(dest) > 100L) {
      status <- "reused"
    } else {
      yy <- y[!is.na(y[[trait]]),c("Taxa",trait),drop=FALSE]
      work <- file.path(base,"work",batch,site,trait,model)
      dir.create(work,recursive=TRUE,showWarnings=FALSE)
      oldwd <- getwd()
      setwd(work)
      tryCatch({
        set.seed(20260930)
        emit_native <- native_plots && identical(model, plot_model)
        run <- gapit_fn(Y=yy, GD=gd, GM=gm, model=model, PCA.total=pca_total,
                        file.output=emit_native, Multiple_analysis=FALSE)
        standardized <- as.data.table(standardize(run$GWAS, gm))
        standardized$Batch <- batch
        standardized$Location <- site
        standardized$Trait <- trait
        standardized$Model <- model
        setcolorder(standardized, c("Batch", "Location", "Trait", "Model", "SNP", "Chromosome", "Position", "P_value"))
        tmp <- paste0(dest,".tmp")
        fwrite(standardized,tmp,sep="\t")
        if (!file.rename(tmp,dest)) stop("Could not replace GWAS table: ",dest)
        if (emit_native) {
          native_dir <- file.path(base, "figures", "gapit_native", batch, site, trait, model)
          dir.create(native_dir, recursive=TRUE, showWarnings=FALSE)
          generated <- list.files(work, recursive=TRUE, full.names=TRUE,
                                  pattern="\\.(png|jpg|jpeg|pdf)$", ignore.case=TRUE)
          generated <- generated[grepl("Manhattan|QQ", basename(generated), ignore.case=TRUE)]
          if (length(generated)) {
            file.copy(generated, file.path(native_dir, basename(generated)), overwrite=TRUE)
            cat("[PLOT] copied ", length(generated), " GAPIT native plot(s) -> ", native_dir, "\n", sep="")
          }
        }
        rm(run, standardized)
        gc(verbose=FALSE)
      }, error=function(e){
        status <<- "failed"
        message <<- conditionMessage(e)
        cat("[WARN] ",batch,"/",site,"/",trait,"/",model,": ",message,"\n",sep="")
      }, finally={setwd(oldwd)})
    }
    k <- k+1L
    manifest[[k]] <- data.frame(Batch=batch, Location=site, Trait=trait, Model=model,
                                 N_observed=n, Status=status, Message=message,
                                 File=dest, stringsAsFactors=FALSE)
    cat("[RUN] ",batch,"/",site,"/",trait,"/",model,": ",status,"; n=",n,"\n",sep="")
  }
}
manifest <- rbindlist(manifest,fill=TRUE)
fwrite(manifest, file.path(base,"tables",paste0("run_manifest_",batch,".tsv")),sep="\t")
if (!any(manifest$Status %in% c("ok","reused"))) {
  cat("[INFO] ",batch,": no observed target phenotype supports GWAS; manifest retained for audit\n",sep="")
}
cat("[DONE] ",batch,": ",sum(manifest$Status %in% c("ok","reused")),
    "/",nrow(manifest)," analyses available\n",sep="")
