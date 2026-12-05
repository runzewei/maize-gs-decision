#!/usr/bin/env Rscript
suppressPackageStartupMessages({library(data.table); library(circlize)})
args <- commandArgs(trailingOnly=TRUE)
if (length(args)!=1L) stop("Usage: Rscript 07_collect_plot_gwas.R PROJECT_ROOT")
root <- normalizePath(args[1],mustWork=TRUE)
base <- file.path(root,"results","07_gwas")
tables <- file.path(base,"tables")
figures <- file.path(base,"figures")
dir.create(tables,recursive=TRUE,showWarnings=FALSE)
dir.create(figures,recursive=TRUE,showWarnings=FALSE)
configured_batches <- Sys.getenv("GS_BATCHES","")
batch_names <- if (nzchar(configured_batches)) strsplit(configured_batches,",",fixed=TRUE)[[1]] else
  sub("^run_manifest_(.*)\\.tsv$","\\1",
      setdiff(list.files(tables,pattern="^run_manifest_.*\\.tsv$"),"run_manifest_all.tsv"))
if (!length(batch_names)) stop("No per-batch GWAS manifests in ",tables)
batches <- setNames(lapply(batch_names, function(batch) {
  sub("\\.tsv$", "", sub("^Y_", "", list.files(file.path(base,"input",batch), pattern="^Y_.*\\.tsv$")))
}), batch_names)
configured_traits <- Sys.getenv("GS_TRAITS","")
selected_traits <- if (nzchar(configured_traits)) strsplit(configured_traits,",",fixed=TRUE)[[1]] else
  unique(unlist(lapply(batch_names,function(batch)
    fread(file.path(tables,paste0("run_manifest_",batch,".tsv")),select="Trait")$Trait)))
traits <- unique(sub("_[1-9][0-9]*$", "", selected_traits))
trait_letters <- setNames(LETTERS[seq_along(traits)],traits)
densities <- unique(sub("^.*_", "", selected_traits))
all_models <- trimws(strsplit(Sys.getenv("MODELS","MLM,FarmCPU,Blink"),",",fixed=TRUE)[[1]])
plot_model <- Sys.getenv("MANHATTAN_MODEL","FarmCPU")
if (!plot_model %in% all_models) plot_model <- all_models[1]
alpha <- 0.05
site_colors <- c(PuC="#BC554D",XuY="#178B7D",YaL="#376CA3",YuL="#795AA9",
                 AnY="#C88932",XiX="#309595")
support_colors <- c("0"="#C2CAD2","1"="#2C7BB6","2"="#F7AA53",
                    "3"="#D85254","4"="#7A3C91")
chr_colors <- c("#4E79A7","#A0CBE8","#59A14F","#8CD17D","#F28E2B",
                "#FFBE7D","#B07AA1","#D4A6C8","#E15759","#FF9D9A")

# Reference lengths are used for chromosome arcs when available.
reference <- Sys.getenv("GS_REFERENCE_FAI", file.path(root,"00_input","reference","B73_RefGen_v3.fa.fai"))
fai <- NULL
if (file.exists(reference)) {
  fai <- fread(reference,header=FALSE,select=1:2)
  fai[,chrom:=suppressWarnings(as.integer(sub("^chr","",V1,ignore.case=TRUE)))]
  fai <- fai[chrom %in% 1:10,.(Chromosome=chrom, Length=as.numeric(V2))]
  if (anyDuplicated(fai$Chromosome)) stop("Duplicate chromosome lengths in reference FAI")
}

all_manifests <- list()
hits_by_batch <- list()
maps <- list()
summary_rows <- list()
for (batch in names(batches)) {
  manifest_file <- file.path(tables,paste0("run_manifest_",batch,".tsv"))
  manifest <- fread(manifest_file)
  all_manifests[[batch]] <- manifest
  gm <- fread(file.path(base,"input",batch,"GM.tsv"))
  if (!identical(names(gm),c("SNP","Chromosome","Position"))) stop("Unexpected GM columns for ",batch)
  gm[,Chromosome:=as.integer(Chromosome)]
  lengths <- gm[,.(Length=max(as.numeric(Position))),by=Chromosome]
  lengths <- merge(data.table(Chromosome=1:10), lengths, by="Chromosome", all.x=TRUE)
  if (anyNA(lengths$Length)) stop("Missing chromosome in GM for ",batch)
  if (!is.null(fai) && all(lengths$Chromosome %in% fai$Chromosome)) {
    ref_len <- fai$Length[match(lengths$Chromosome,fai$Chromosome)]
    if (any(lengths$Length > ref_len)) stop("GM position exceeds selected reference FAI in ",batch)
    lengths[,Length:=ref_len]
  }
  lengths[,Offset:=shift(cumsum(Length), fill=0)]
  lengths[,Center:=Offset+Length/2]
  maps[[batch]] <- lengths
  successes <- manifest[Status %in% c("ok","reused")]
  if (!nrow(successes)) {
    hits_by_batch[[batch]] <- data.table(Batch=character(),TraitBase=character(),Density=character(),
      SNP=character(),Chromosome=integer(),Position=numeric(),LocationSupport=integer(),
      LocationsTested=integer(),BestP=numeric(),SupportingSites=character(),ModelsAtSupportingSites=character())
    cat("[INFO] ",batch,": no observed target phenotype; GWAS figure panel will be empty\n",sep="")
    next
  }
  locations <- list()
  for (i in seq_len(nrow(successes))) {
    row <- successes[i]
    path <- as.character(row$File)
    if (!file.exists(path) || file.size(path)==0) stop("Missing expected GWAS result: ",path)
    assoc <- fread(path,select=c("SNP","Chromosome","Position","P_value"))
    assoc[,`:=`(SNP=as.character(SNP), Chromosome=as.integer(Chromosome),
                Position=as.numeric(Position), P_value=as.numeric(P_value))]
    if (!nrow(assoc) || any(!is.finite(assoc$P_value)) ||
        any(assoc$P_value <= 0 | assoc$P_value > 1) || anyDuplicated(assoc$SNP)) {
      stop("Invalid association results: ",path)
    }
    trait <- sub("_[1-9][0-9]*$","",as.character(row$Trait))
    density <- if (grepl("_[1-9][0-9]*$", as.character(row$Trait))) sub("^.*_","",as.character(row$Trait)) else "unspecified"
    site <- as.character(row$Location)
    model <- as.character(row$Model)
    threshold <- alpha/nrow(assoc)
    summary_rows[[length(summary_rows)+1L]] <- data.table(
      Batch=batch, Location=site, Trait=as.character(row$Trait), Model=model,
      N_observed=as.integer(row$N_observed), N_markers=nrow(assoc),
      Bonferroni_P=threshold, Min_P=min(assoc$P_value),
      N_significant=sum(assoc$P_value <= threshold))
    assoc[,`:=`(Batch=batch, Location=site, Model=model, TraitBase=trait,
                Density=density, IsSignificant=P_value<=threshold)]
    locations[[length(locations)+1L]] <- assoc[,.(Batch,Location,Model,TraitBase,Density,
                                                 SNP,Chromosome,Position,P_value,IsSignificant)]
  }
  loc <- rbindlist(locations)
  # First collapse models within a site, then count distinct supporting sites.
  local <- loc[,.(LocationSignificant=any(IsSignificant),BestP=min(P_value),
                  SupportingModels=paste(sort(unique(Model[IsSignificant])),collapse=";")),
               by=.(Batch,TraitBase,Density,SNP,Chromosome,Position,Location)]
  hits <- local[,.(LocationSupport=sum(LocationSignificant),LocationsTested=uniqueN(Location),
                  BestP=min(BestP),SupportingSites=paste(sort(unique(Location[LocationSignificant])),collapse=";"),
                  ModelsAtSupportingSites=paste(sort(unique(unlist(strsplit(
                    SupportingModels[LocationSignificant],";",fixed=TRUE)))),collapse=";")),
                by=.(Batch,TraitBase,Density,SNP,Chromosome,Position)]
  if (any(hits$LocationSupport > length(batches[[batch]]))) stop("Impossible location support in ",batch)
  hits_by_batch[[batch]] <- hits
  cat("[INFO] ",batch,": ",nrow(successes)," GWAS results, ",
      nrow(hits[LocationSupport>0])," location-supported trait-marker hits\n",sep="")
}
fwrite(rbindlist(all_manifests),file.path(tables,"run_manifest_all.tsv"),sep="\t",na="NA")
fwrite(rbindlist(summary_rows),file.path(tables,"gwas_summary_by_site_trait_model.tsv"),sep="\t")
all_hits <- rbindlist(hits_by_batch,fill=TRUE)
if (!nrow(all_hits)) all_hits <- hits_by_batch[[1]][0]
fwrite(all_hits,file.path(tables,"location_support_all_markers.tsv"),sep="\t")
significant <- rbindlist(lapply(hits_by_batch,function(x) x[LocationSupport>0]),fill=TRUE)
if (!nrow(significant)) significant <- hits_by_batch[[1]][0]
fwrite(significant,file.path(tables,"location_supported_hits.tsv"),sep="\t")

cat("[DONE] GWAS summary and location-support tables: ",base,"\n",sep="")
