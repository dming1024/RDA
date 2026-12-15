# enrichment_analysis :: core analysis library
#
# Entry point: run_enrichment(inputs, params, output_dir)
# Hypergeometric over-representation test with BH multiple-testing correction.

.rda_resolve <- function(rel) {
  rel <- as.character(rel)[1]
  is_abs <- grepl("^(/|[A-Za-z]:[\\\\/])", rel)
  p <- if (is_abs) rel else file.path(Sys.getenv("RDA_WORKSPACE"), rel)
  normalizePath(p, winslash = "/", mustWork = FALSE)
}

.rda_read_table <- function(path) {
  path <- .rda_resolve(path)
  if (!file.exists(path)) stop(sprintf("file not found: %s", path))
  probe <- readLines(path, n = 1L, warn = FALSE)
  if (!length(probe)) stop(sprintf("empty file: %s", path))
  sep <- if (grepl("\t", probe[1], fixed = TRUE)) "\t"
         else if (grepl(",", probe[1], fixed = TRUE)) ","
         else if (grepl(";", probe[1], fixed = TRUE)) ";"
         else ""
  utils::read.table(path, header = TRUE, sep = sep, quote = "\"",
                    comment.char = "", check.names = FALSE,
                    stringsAsFactors = FALSE, fill = TRUE,
                    na.strings = c("NA", "NaN", "null", ""),
                    fileEncoding = "UTF-8")
}

.rda_write_csv <- function(df, path) {
  dir.create(dirname(path), recursive = TRUE, showWarnings = FALSE)
  utils::write.csv(df, path, row.names = FALSE, na = "", fileEncoding = "UTF-8")
}

.rda_write_json <- function(obj, path) {
  js <- jsonlite::toJSON(obj, auto_unbox = TRUE, null = "null", na = "null",
                         digits = NA, pretty = TRUE)
  dir.create(dirname(path), recursive = TRUE, showWarnings = FALSE)
  writeLines(as.character(js), path, useBytes = TRUE)
}

.rda_read_gmt <- function(path) {
  lines <- readLines(path, warn = FALSE)
  lines <- lines[nzchar(trimws(lines))]
  sets <- list()
  for (line in lines) {
    parts <- strsplit(line, "\t", fixed = TRUE)[[1]]
    if (length(parts) < 3L) next
    name <- trimws(parts[1])
    genes <- trimws(parts[3:length(parts)])
    genes <- unique(genes[nzchar(genes)])
    if (nzchar(name) && length(genes)) sets[[name]] <- genes
  }
  sets
}

run_enrichment <- function(inputs, params, output_dir) {
  df <- .rda_read_table(inputs$de_result)
  cn <- tolower(colnames(df))
  need <- c("gene", "logfc", "padj")
  if (!all(need %in% cn)) {
    stop(sprintf("de_result must have columns gene, logFC, padj; found: %s",
                 paste(colnames(df), collapse = ", ")))
  }
  gene <- as.character(df[[match("gene", cn)]])
  logfc <- suppressWarnings(as.numeric(df[[match("logfc", cn)]]))
  padj <- suppressWarnings(as.numeric(df[[match("padj", cn)]]))

  padj_cut <- as.numeric(params$padj_cutoff)[1]
  lfc_cut <- as.numeric(params$lfc_cutoff)[1]
  direction <- tolower(as.character(params$direction)[1])
  if (!direction %in% c("up", "down", "all")) stop("direction must be up/down/all")
  min_size <- as.integer(params$min_gene_set_size)[1]
  max_size <- as.integer(params$max_gene_set_size)[1]

  background <- unique(gene[!is.na(gene) & nzchar(gene)])
  sig <- !is.na(padj) & padj < padj_cut & !is.na(logfc) & abs(logfc) > lfc_cut
  if (direction == "up") sig <- sig & logfc > 0
  if (direction == "down") sig <- sig & logfc < 0
  selected <- unique(gene[sig])
  selected <- intersect(selected, background)

  if (!is.null(inputs$gene_sets) && nzchar(as.character(inputs$gene_sets)[1])) {
    gmt_path <- .rda_resolve(inputs$gene_sets)
    source_label <- basename(gmt_path)
  } else {
    gmt_path <- file.path(Sys.getenv("RDA_SKILL_DIR"), "resources", "demo_pathways.gmt")
    source_label <- "bundled_demo_gene_sets"
  }
  if (!file.exists(gmt_path)) stop(sprintf("gene set GMT not found: %s", gmt_path))
  gene_sets <- .rda_read_gmt(gmt_path)
  if (!length(gene_sets)) stop("gene set file contained no valid GMT entries")

  N <- length(background)
  n <- length(selected)
  rows <- list()
  for (name in names(gene_sets)) {
    in_bg <- intersect(unique(gene_sets[[name]]), background)
    K <- length(in_bg)
    if (K < min_size || K > max_size) next
    overlap <- intersect(in_bg, selected)
    k <- length(overlap)
    if (N <= 1L) next
    expected <- n * K / N
    fold <- if (expected > 0) k / expected else 0
    pval <- if (k < 1L) 1 else stats::phyper(k - 1L, K, N - K, n, lower.tail = FALSE)
    rows[[length(rows) + 1L]] <- list(
      pathway = name, n_genes = K, n_background = N, n_overlap = k,
      expected = expected, fold_enrichment = fold, pvalue = pval
    )
  }

  if (length(rows)) {
    res <- do.call(rbind, lapply(rows, as.data.frame, stringsAsFactors = FALSE))
    res$padj <- stats::p.adjust(res$pvalue, method = "BH")
    res <- res[order(res$padj, res$pvalue, -res$fold_enrichment), , drop = FALSE]
    rownames(res) <- NULL
  } else {
    res <- data.frame(
      pathway = character(0), n_genes = numeric(0), n_background = numeric(0),
      n_overlap = numeric(0), expected = numeric(0),
      fold_enrichment = numeric(0), pvalue = numeric(0), padj = numeric(0),
      stringsAsFactors = FALSE
    )
  }

  .rda_write_csv(res, file.path(output_dir, "enrichment_result.csv"))
  n_sig_pathway <- sum(!is.na(res$padj) & res$padj < padj_cut)
  hit_idx <- which(res$n_overlap > 0)
  top_pathway <- if (length(hit_idx)) res$pathway[hit_idx[1]] else NA_character_
  summary_obj <- list(
    direction = direction,
    n_selected_genes = n,
    n_background_genes = N,
    n_gene_sets = length(gene_sets),
    n_pathways_tested = nrow(res),
    n_significant_pathways = as.integer(n_sig_pathway),
    top_pathway = top_pathway,
    padj_cutoff = padj_cut,
    lfc_cutoff = lfc_cut,
    gene_set_source = source_label
  )
  .rda_write_json(summary_obj, file.path(output_dir, "enrichment_summary.json"))

  png(file.path(output_dir, "enrichment.png"), width = 1200, height = 900, res = 150)
  on.exit(grDevices::dev.off(), add = TRUE)
  if (nrow(res)) {
    top <- utils::head(res, 10L)
    score <- -log10(pmax(top$padj, .Machine$double.xmin))
    ord <- rev(seq_len(nrow(top)))
    graphics::par(mar = c(5, 10, 4, 2) + 0.1)
    graphics::barplot(score[ord], names.arg = top$pathway[ord], horiz = TRUE,
                      las = 1, cex.names = 0.7,
                      col = ifelse(top$padj[ord] < padj_cut, "#d62728", "grey60"),
                      border = NA, xlab = "-log10(adjusted p-value)",
                      main = sprintf("Enrichment (%s, %d selected genes)",
                                     direction, n))
  } else {
    graphics::plot.new()
    graphics::title(main = "No gene sets tested")
    graphics::text(0.5, 0.5, sprintf("%d selected genes; no overlap with gene sets", n))
  }
  grDevices::dev.off()
  on.exit()
  cat(sprintf("[enrichment] direction=%s selected=%d sets_tested=%d significant=%d\n",
              direction, n, nrow(res), n_sig_pathway))
  invisible(summary_obj)
}
