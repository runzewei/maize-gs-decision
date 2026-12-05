#!/usr/bin/env Rscript
# GAPIT-inspired circular views generated from the exact tested association tables.
suppressPackageStartupMessages({library(data.table); library(circlize)})
args <- commandArgs(trailingOnly=TRUE)
if (length(args)!=1L) stop("Usage: Rscript 07_plot_gwas_circular.R PROJECT_ROOT")
root <- normalizePath(args[1], mustWork=TRUE)
base <- file.path(root,"results","07_gwas")
out <- file.path(base,"figures","circular")
dir.create(out,recursive=TRUE,showWarnings=FALSE)
unlink(list.files(out,pattern="^(gwas_circos__|location_support_circos__).*\\.(png|pdf)$",
                  full.names=TRUE))
manifest <- fread(file.path(base,"tables","run_manifest_all.tsv"))
manifest <- manifest[Status %in% c("ok","reused")]
batches <- if (nzchar(Sys.getenv("GS_BATCHES","")))
  trimws(strsplit(Sys.getenv("GS_BATCHES"),",",fixed=TRUE)[[1]]) else unique(manifest$Batch)
traits <- if (nzchar(Sys.getenv("GS_TRAITS","")))
  trimws(strsplit(Sys.getenv("GS_TRAITS"),",",fixed=TRUE)[[1]]) else unique(manifest$Trait)
models <- if (nzchar(Sys.getenv("MODELS","")))
  trimws(strsplit(Sys.getenv("MODELS"),",",fixed=TRUE)[[1]]) else unique(manifest$Model)
models <- models[nzchar(models)]
chr_col <- rep(c("#E15759","#F2B54B","#8CC08B","#5790C2","#B98ABC"),2)
support_col <- c("#B9C2CB","#2F8DAD","#E3AD42","#D96A50","#8B65AE")
density_breaks <- c(-Inf,0,5,10,15,20,25,30,35,40,45,Inf)
density_labels <- c("0","1-5","6-10","11-15","16-20","21-25","26-30","31-35","36-40","41-45",">45")
density_colors <- c("#F1F1F1","#4D9221","#66BD63","#A6D96A","#D9EF8B",
                    "#FFF176","#FDD835","#FB8C00","#F4511E","#D73027","#ED1C24")
bin_bp <- 1e6
safe <- function(x) gsub("[^A-Za-z0-9_.-]","_",x)

lengths_for <- function(batch) {
  gm <- fread(file.path(base,"input",batch,"GM.tsv"),select=c("SNP","Chromosome","Position"))
  gm[,Chromosome:=suppressWarnings(as.integer(sub("^chr","",Chromosome,ignore.case=TRUE)))]
  gm[,Position:=suppressWarnings(as.numeric(Position))]
  gm <- unique(gm[Chromosome %in% 1:10 & is.finite(Position) & Position>0],
               by=c("SNP","Chromosome","Position"))
  z <- gm[,.(Length=max(Position)),by=Chromosome]
  fai <- Sys.getenv("GS_REFERENCE_FAI", file.path(root,"00_input","reference","B73_RefGen_v3.fa.fai"))
  if (file.exists(fai)) {
    f <- fread(fai,header=FALSE,select=1:2)
    f[,Chromosome:=suppressWarnings(as.integer(sub("^chr","",V1,ignore.case=TRUE)))]
    for (i in seq_len(nrow(z))) {
      hit <- f[Chromosome==z$Chromosome[i],as.numeric(V2)]
      if (length(hit)==1L && is.finite(hit) && hit>=z$Length[i]) z$Length[i] <- hit
    }
  }
  setorder(z,Chromosome)
  if (!identical(z$Chromosome,1:10)) stop("Missing chromosome in GM: ",batch)
  # The outer ring is the count of unique GM markers per 1-Mb window.
  gm[,BinStart:=floor((Position-1)/bin_bp)*bin_bp]
  bins <- rbindlist(lapply(seq_len(nrow(z)),function(i)
    data.table(Chromosome=z$Chromosome[i],BinStart=seq(0,z$Length[i]-1,by=bin_bp))))
  bins[,BinEnd:=pmin(BinStart+bin_bp,z$Length[match(Chromosome,z$Chromosome)])]
  counts <- gm[,.(N_marker=.N),by=.(Chromosome,BinStart)]
  density <- counts[bins,on=.(Chromosome,BinStart)]
  density[is.na(N_marker),N_marker:=0L]
  density[,DensityClass:=as.integer(cut(N_marker,breaks=density_breaks,
                                        include.lowest=TRUE,right=TRUE))]
  density[,Fill:=density_colors[DensityClass]]
  setorder(density,Chromosome,BinStart)
  list(chr=z,density=density)
}

open_device <- function(file,format) {
  if (format=="png") {
    if (capabilities("cairo")) png(file,width=2400,height=2400,res=220,type="cairo")
    else png(file,width=2400,height=2400,res=220)
  } else {
    pdf(file,width=11,height=11,useDingbats=FALSE)
  }
}
init_circle <- function(genome) {
  chr <- genome$chr
  density <- genome$density
  circos.clear()
  circos.par(start.degree=90,gap.after=rep(1.6,10),track.margin=c(.006,.006),
             cell.padding=c(0,0,0,0),points.overflow.warning=FALSE)
  circos.initialize(factors=as.character(chr$Chromosome),
                    xlim=cbind(rep(0,10),chr$Length))
  circos.trackPlotRegion(ylim=c(0,1),track.height=.065,bg.border=NA,
    panel.fun=function(x,y) {
      id <- as.integer(CELL_META$sector.index)
      xx <- density[Chromosome==id]
      if (nrow(xx)) circos.rect(xx$BinStart,0,xx$BinEnd,1,col=xx$Fill,border=NA)
      circos.rect(CELL_META$xlim[1],0,CELL_META$xlim[2],1,
                  col=NA,border="#B7C1C5",lwd=.45)
      circos.text(mean(CELL_META$xlim),1.6,paste0("Chr",id),cex=.54,
                  facing="bending.outside",niceFacing=TRUE)
    })
}
draw_track <- function(z,label,genome,mode="p",track_height=.18) {
  z <- copy(z)
  z[,Chromosome:=suppressWarnings(as.integer(sub("^chr","",Chromosome,ignore.case=TRUE)))]
  z[,Position:=suppressWarnings(as.numeric(Position))]
  z[,P_value:=suppressWarnings(as.numeric(P_value))]
  z <- z[Chromosome %in% 1:10 & is.finite(Position) & is.finite(P_value) &
           Position>0 & P_value>0 & P_value<=1]
  z[,Length:=genome$chr$Length[match(Chromosome,genome$chr$Chromosome)]]
  z <- z[Position<=Length]
  z[,Length:=NULL]
  tested <- uniqueN(z,by=c("Chromosome","Position"))
  threshold <- if (tested) -log10(.05/tested) else 6
  # Keep the complete non-significant background, as in GAPIT's native circle.
  z[,Score:=-log10(pmax(P_value,.Machine$double.xmin))]
  ymax <- if (tested) min(12,max(6,min(12,max(z$Score)+.3),threshold+.4)) else 6
  z[,PlotScore:=pmin(Score,ymax-.03)]
  circos.trackPlotRegion(ylim=c(0,ymax),track.height=track_height,
    bg.border="#D5DEE1",bg.col="#FCFDFD",
    panel.fun=function(x,y) {
      sector <- as.integer(CELL_META$sector.index)
      xx <- z[Chromosome==sector]
      if (nrow(xx)) {
        if (mode=="support") {
          support <- pmin(4L,pmax(0L,as.integer(xx$LocationSupport)))
          background <- xx[support==0L]
          foreground <- xx[support>0L]
          if (nrow(background)) circos.points(background$Position,background$PlotScore,
            pch=16,cex=.25,col=adjustcolor(chr_col[sector],alpha.f=.42))
          if (nrow(foreground)) circos.points(foreground$Position,foreground$PlotScore,
            pch=21,cex=.79,bg=support_col[support[support>0L]+1L],
            col="#193C4A")
        } else {
          cols <- rep(adjustcolor(chr_col[sector],alpha.f=.78),nrow(xx))
          cols[xx$P_value<=.05/tested] <- "#D52B42"
          circos.points(xx$Position,xx$PlotScore,pch=16,cex=.39,col=cols)
        }
      }
      if (mode!="support" && tested) circos.lines(CELL_META$xlim,
        rep(min(ymax,threshold),2),col="#D52B42",lty=2,lwd=.9)
    })
  # Track labels are placed in the center with the same outside-to-inside order.
  invisible(tested)
}
render_pair <- function(stem,title,genome,tracks,mode) {
  if (!length(tracks)) return(invisible(NULL))
  for (format in c("pdf","png")) {
    file <- file.path(out,paste0(stem,".",format))
    open_device(file,format)
    tryCatch({
      par(mar=c(1,1,4,1))
      init_circle(genome)
      counts <- integer(length(tracks))
      height <- min(.18,.65/length(tracks))
      for (i in seq_along(tracks)) counts[i] <- draw_track(tracks[[i]],names(tracks)[i],genome,mode,height)
      title(main=title,cex.main=1.35,col.main="#1D3B48",line=1.5)
      text(0,0,paste(names(tracks),collapse="\n"),cex=.74,font=2,col="#294A5A")
      legend("bottom",legend=paste(names(tracks),paste0("(",counts," SNPs)")),
             pch=16,col=rep("#496273",length(tracks)),bty="n",horiz=TRUE,
             cex=.66,xpd=NA,inset=c(0,-.025))
      legend("topright",legend=density_labels,fill=density_colors,title="SNPs / Mb",
             bty="n",cex=.52,inset=c(.02,.08))
      if (mode=="support") legend("bottomright",
             legend=c("0 sites (tested)",paste0(1:4," sites (significant)")),
             pch=c(16,rep(21,4)),pt.bg=c(NA,support_col[2:5]),
             col=c("#AAB8BD",rep("#193C4A",4)),bty="n",cex=.56,inset=c(.02,.10))
      else legend("bottomright",legend="Bonferroni significant",
             pch=16,col="#D52B42",bty="n",cex=.62,inset=c(.02,.10))
      circos.clear()
    },finally=dev.off())
  }
}
hits_file <- file.path(base,"tables","location_support_all_markers.tsv")
if (!file.exists(hits_file)) stop("Missing all-marker support table; rerun 07_collect_plot_gwas.R: ",hits_file)
hits <- fread(hits_file)
index <- list()
for (batch in batches) {
  files_batch <- manifest[Batch==batch & Trait %in% traits & Model %in% models]
  if (!nrow(files_batch)) next
  genome <- lengths_for(batch)
  for (site in unique(files_batch$Location)) {
    for (trait in unique(files_batch[Location==site]$Trait)) {
      files <- files_batch[Location==site & Trait==trait]
      tracks <- list()
      for (model in models) {
        path <- files[Model==model,File]
        if (length(path)!=1L || !file.exists(path)) next
        tracks[[model]] <- fread(path,select=c("Chromosome","Position","P_value"))
      }
      if (!length(tracks)) next
      stem <- paste0("gwas_circos__",safe(batch),"__",safe(site),"__",safe(trait))
      render_pair(stem,paste(batch,site,trait,"GWAS | GAPIT associations",sep="  ·  "),
                  genome,tracks,"p")
      index[[length(index)+1L]] <- data.table(Type="GWAS",Batch=batch,
        Location=site,Trait=trait,PNG=file.path(out,paste0(stem,".png")),
        PDF=file.path(out,paste0(stem,".pdf")))
    }
  }
  if (nrow(hits)) {
    loc <- hits[Batch==batch]
    if (nrow(loc)) {
      tracks <- list()
      for (trait in traits) {
        base_trait <- sub("_[1-9][0-9]*$","",trait)
        density <- sub("^.*_","",trait)
        z <- loc[TraitBase==base_trait & Density==density]
        if (nrow(z)) {
          z[,P_value:=BestP]
          tracks[[trait]] <- z
        }
      }
      # A circular page remains readable with up to six rings.
      if (length(tracks)) {
        stem <- paste0("location_support_circos__",safe(batch))
        render_pair(stem,paste(batch,"location support",sep="  ·  "),genome,tracks,"support")
        index[[length(index)+1L]] <- data.table(Type="LocationSupport",Batch=batch,Location="all",Trait="all",
          PNG=file.path(out,paste0(stem,".png")),PDF=file.path(out,paste0(stem,".pdf")))
      }
    }
  }
}
index_file <- file.path(base,"tables","circular_plot_index.tsv")
if (length(index)) {
  fwrite(rbindlist(index),index_file,sep="\t")
} else {
  fwrite(data.table(Type=character(),Batch=character(),Location=character(),Trait=character(),
                    PNG=character(),PDF=character()),index_file,sep="\t")
}
cat("[DONE] ",length(index)," circular PNG/PDF pairs in ",out,"\n",sep="")
