# gsea_prerank :: core analysis library
#
# Entry point: run_gsea_prerank(inputs, params, output_dir)
# Pre-ranked gene set enrichment analysis (fgsea) over a DE result table.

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

run_gsea_prerank <- function(inputs, params, output_dir) {
  df <- .rda_read_table(inputs$de_result)
  cn <- tolower(colnames(df))
  if (!all(c("gene", "logfc") %in% cn)) {
    stop(sprintf("de_result must have columns gene, logFC; found: %s",
                 paste(colnames(df), collapse = ", ")))
  }
  gene <- as.character(df[[match("gene", cn)]])
  logfc <- suppressWarnings(as.numeric(df[[match("logfc", cn)]]))

  metric <- tolower(as.character(params$ranking_metric)[1])
  if (!metric %in% c("signed_logp", "logfc")) {
    stop("ranking_metric must be signed_logp or logfc")
  }
  if (metric == "signed_logp") {
    pidx <- if ("pvalue" %in% cn) match("pvalue", cn)
            else if ("padj" %in% cn) match("padj", cn)
            else NA_integer_
    if (is.na(pidx)) {
      stop("de_result needs pvalue or padj for signed_logp ranking")
    }
    p <- suppressWarnings(as.numeric(df[[pidx]]))
    p[!is.finite(p) | p <= 0] <- .Machine$double.xmin
    p[p > 1] <- 1
    score <- sign(logfc) * -log10(p)
  } else {
    score <- logfc
  }

  keep <- !is.na(gene) & nzchar(gene) & is.finite(logfc) & is.finite(score)
  gene <- gene[keep]
  score <- score[keep]
  if (length(gene) < 2L) stop("fewer than 2 genes with valid ranking scores")

  # Deduplicate gene ids deterministically: keep the largest |score|.
  ord <- order(-abs(score), gene)
  gene <- gene[ord]
  score <- score[ord]
  uniq <- !duplicated(gene)
  gene <- gene[uniq]
  score <- score[uniq]
  stats_vec <- stats::setNames(score, gene)
  stats_vec <- stats_vec[!is.na(stats_vec) & is.finite(stats_vec)]
  if (length(stats_vec) < 2L) stop("fewer than 2 unique genes with valid scores")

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

  min_size <- as.integer(params$min_gene_set_size)[1]
  max_size <- as.integer(params$max_gene_set_size)[1]
  padj_cut <- as.numeric(params$padj_cutoff)[1]

  sets_filtered <- lapply(gene_sets, function(g) intersect(unique(g), names(stats_vec)))
  sets_filtered <- sets_filtered[vapply(sets_filtered, length, integer(1)) > 0L]

  empty_out <- data.frame(
    pathway = character(0), size = numeric(0), ES = numeric(0),
    NES = numeric(0), pvalue = numeric(0), padj = numeric(0),
    leading_edge = character(0), stringsAsFactors = FALSE
  )

  if (!length(sets_filtered)) {
    out <- empty_out
  } else {
    res <- tryCatch({
      set.seed(42)
      suppressWarnings(
        fgsea::fgsea(
          pathways = sets_filtered,
          stats = stats_vec,
          minSize = min_size,
          maxSize = max_size,
          nPermSimple = 1000L,
          nproc = 1L
        )
      )
    }, error = function(e) {
      stop(sprintf("fgsea failed: %s", conditionMessage(e)))
    })

    if (nrow(res) == 0L) {
      out <- empty_out
    } else {
      leading <- vapply(
        res$leadingEdge,
        function(x) paste(as.character(x), collapse = "/"),
        character(1)
      )
      out <- data.frame(
        pathway = as.character(res$pathway),
        size = as.numeric(res$size),
        ES = as.numeric(res$ES),
        NES = as.numeric(res$NES),
        pvalue = as.numeric(res$pval),
        padj = as.numeric(res$padj),
        leading_edge = leading,
        stringsAsFactors = FALSE
      )
      out <- out[order(out$padj, out$pvalue, -abs(out$NES), out$pathway), , drop = FALSE]
      rownames(out) <- NULL
    }
  }

  .rda_write_csv(out, file.path(output_dir, "gsea_result.csv"))
  n_sig <- sum(!is.na(out$padj) & out$padj < padj_cut)
  top_pathway <- if (nrow(out)) out$pathway[1] else NA_character_
  summary_obj <- list(
    ranking_metric = metric,
    n_genes = length(stats_vec),
    n_gene_sets = length(gene_sets),
    n_pathways_tested = nrow(out),
    n_significant_pathways = as.integer(n_sig),
    top_pathway = top_pathway,
    padj_cutoff = padj_cut,
    min_gene_set_size = min_size,
    max_gene_set_size = max_size,
    gene_set_source = source_label
  )
  .rda_write_json(summary_obj, file.path(output_dir, "gsea_summary.json"))

  png(file.path(output_dir, "gsea_plot.png"), width = 1200, height = 900, res = 150)
  on.exit(grDevices::dev.off(), add = TRUE)
  if (nrow(out)) {
    top <- utils::head(out, 10L)
    ord <- rev(seq_len(nrow(top)))
    vals <- top$NES[ord]
    if (all(is.na(vals))) vals <- rep(0, length(vals))
    cols <- ifelse(!is.na(top$padj[ord]) & top$padj[ord] < padj_cut,
                   ifelse(vals >= 0, "#d62728", "#1f77b4"), "grey60")
    graphics::par(mar = c(5, 10, 4, 2) + 0.1)
    graphics::barplot(vals, names.arg = top$pathway[ord], horiz = TRUE,
                      las = 1, cex.names = 0.7, col = cols, border = NA,
                      xlab = "Normalized enrichment score (NES)",
                      main = sprintf("Pre-ranked GSEA (%s, %d genes)", metric,
                                     length(stats_vec)))
    graphics::abline(v = 0, col = "grey40", lty = 2)
  } else {
    graphics::plot.new()
    graphics::title(main = "No gene sets tested")
    graphics::text(0.5, 0.5, "No gene sets passed size/overlap filters")
  }
  grDevices::dev.off()
  on.exit()
  cat(sprintf("[gsea_prerank] genes=%d sets_tested=%d significant=%d\n",
              length(stats_vec), nrow(out), n_sig))
  invisible(summary_obj)
}
