# Verification (synthetic data only)

- Python syntax: passed (`compileall`).
- Bash syntax: passed (`bash -n`).
- End-to-end: kernel_ridge backend, 3 batches, 30 materials/batch, 40 SNPs, 3 sites/batch, 2 repeated material-group holdouts, 8 model strategies.
- Saved models: 24 (8 x 2 holdouts + 8 full-2023 models).
- Predictions: 1726 rows; all prediction values finite.
- Checked: same material never crosses train/test within a holdout; auxiliary missing-value exclusions; common-sample metrics; Top-K bounded and precision/recall equality; nine figure sets; independent inference does not use test target values; test weather does not refit training means; exact environmental SHAP sums to prediction change from the environmental background.
- Test log: verification/smoke.log. Test data and numerical performance are synthetic and are not biological findings.
- Not executed: BGLR/R (Rscript not installed here), real maize inputs, comparison with the unavailable historical GDD script, posterior MCMC convergence.

BGLR implementation reference: https://github.com/gdlc/BGLR-R/blob/master/inst/md/RKHS.md

## v8 input correction

Re-ran the synthetic end-to-end test with all input files inside 00_input: PASS. Verified v7 paths are rejected before VCF loading: PASS. Injected a single cross-site parent conflict: the pipeline exported all 3 conflicting source rows and stopped: PASS. Real v8 paths and table columns remain unverified until the actual inventory is provided.

## Configured v8 inputs

Paths and required headers matched supplied inventory: PASS. NASA-style YYYYMMDD dates and mapped weather fields in synthetic end-to-end test: PASS. Reusing CHROM/POS/REF/ALT prior variants, with 5 matched SNPs and one non-common SNP audited: PASS. Actual maize file contents and BGLR remain untested.
