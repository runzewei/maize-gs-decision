#!/usr/bin/env Rscript
args <- commandArgs(trailingOnly=TRUE)
if(length(args)!=5) stop('Usage: train_bglr.R directory nIter burnIn thin seed')
if(!requireNamespace('BGLR',quietly=TRUE)) stop('Install BGLR first: install.packages("BGLR")')
d <- args[1]; nIter <- as.integer(args[2]); burnIn <- as.integer(args[3]); thin <- as.integer(args[4])
if(nIter<=burnIn || burnIn<0 || thin<1) stop('Invalid MCMC settings')
set.seed(as.integer(args[5]))
y <- scan(file.path(d,'y.tsv'),quiet=TRUE)
components <- readLines(file.path(d,'components.txt'))
Ks <- lapply(components,function(k) as.matrix(read.table(file.path(d,paste0(k,'.tsv')),header=FALSE)))
ETA <- lapply(Ks,function(K) list(K=K,model='RKHS',tolD=1e-10))
names(ETA) <- components
cat(sprintf('[BGLR] training n=%d components=%s nIter=%d burnIn=%d thin=%d\n',length(y),paste(components,collapse=','),nIter,burnIn,thin))
fm <- BGLR::BGLR(y=y,ETA=ETA,nIter=nIter,burnIn=burnIn,thin=thin,verbose=FALSE,saveAt=file.path(d,'chain_'))
saveRDS(fm,file.path(d,'model.rds'))
write.table(fm$mu,file.path(d,'intercept.tsv'),row.names=FALSE,col.names=FALSE,quote=FALSE)
# Project posterior mean training effects into retained kernel eigenvectors.
# This implements inductive GP conditional-mean prediction with K(new,train).
for(j in seq_along(components)) {
  eig <- eigen(Ks[[j]],symmetric=TRUE)
  keep <- eig$values>1e-10
  if(!any(keep)) stop('Kernel has no retained positive eigenvalues')
  V <- eig$vectors[,keep,drop=FALSE]
  b <- as.vector(V %*% (as.vector(crossprod(V,fm$ETA[[j]]$u))/eig$values[keep]))
  error <- max(abs(as.vector(Ks[[j]] %*% b)-fm$ETA[[j]]$u))
  if(!is.finite(error) || error>1e-5*max(1,max(abs(fm$ETA[[j]]$u)))) stop('Posterior kernel projection failed')
  write.table(b,file.path(d,paste0(components[j],'_dual.tsv')),row.names=FALSE,col.names=FALSE,quote=FALSE)
  cat(sprintf('[BGLR] %s projection error=%.3g\n',components[j],error))
}
write.table(data.frame(component=components,posterior_variance=sapply(fm$ETA,function(z)z$varU)),file.path(d,'variance_components.tsv'),sep='\t',row.names=FALSE,quote=FALSE)
cat('[BGLR] saved posterior model and prediction coefficients\n')
