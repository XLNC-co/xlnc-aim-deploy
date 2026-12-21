# reference_model.R
#
# What it computes: for every seatable record of the Cal-2027.01 table, the nine
# category probabilities of the partial credit model at theta = -6, -5.5, ..., 6.
# It uses base R only (no package is loaded) and the public step file and the
# public severity table only.
#
# How the thresholds are built: for a seat with step values s[1..8] and the
# severity_logit b of its table record,
#     t[k] = s[k] - mean(s) + b
#     P(x = k | theta) = exp(k * theta - sum(t[1..k])) / sum over j = 0..8 of the same form
# The probabilities are computed on the log scale (log-sum-exp), so the very
# small tail probabilities stay accurate.
#
# A cell is named by its level (the table field "order") and its
# rank_within_order. The category runs from 0 to 8.
#
# How to run (from the repository root; Rscript is part of an R installation):
#     Rscript tools/certainty/reference_model.R
#         prints the probabilities as CSV (level,rank,theta,category,probability)
#     Rscript tools/certainty/reference_model.R --out probabilities.csv
#         writes the same CSV to a file
#     Rscript tools/certainty/reference_model.R --engine engine_probabilities.csv
#         compares with a CSV of the same five columns made by the Python
#         scorer (engine side) and prints the largest absolute and relative
#         differences and where they occur. The exit status is 1 when a limit
#         is exceeded.
# Options: --steps FILE (default data/step_values_cal_2027_01.json)
#          --table FILE (default ui/severity_table/PUBLISHED_SEVERITY_TABLE.json)
#          --abs-limit X (default 1e-12)   --rel-limit X (default 1e-10)
# The relative difference of two values p and q is abs(p - q) / max(p, q).
#
# JSON: base R has no JSON reader, so this file has a small one. It relies on the
# canonical form the two files are written in (ASCII, standard JSON, no NaN, no
# Infinity) and stops with an error on anything it does not understand.

# ---------------------------------------------------------------- JSON reader

json_null <- structure(list(), class = "json_null")
is_json_null <- function(x) inherits(x, "json_null")

json_tokens <- function(text) {
  if (grepl("[^\\x01-\\x7F]", text, perl = TRUE)) {
    stop("JSON text holds a byte outside ASCII; not the canonical form", call. = FALSE)
  }
  pattern <- paste0(
    "\"(?:[^\"\\\\\\x00-\\x1F]|\\\\.)*\"",
    "|-?(?:0|[1-9][0-9]*)(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?",
    "|true|false|null|[][{}:,]|\\S"
  )
  m <- gregexpr(pattern, text, perl = TRUE)
  regmatches(text, m)[[1]]
}

json_decode_string <- function(tok) {
  body <- substr(tok, 2L, nchar(tok) - 1L)
  if (!grepl("\\", body, fixed = TRUE)) return(body)
  chars <- strsplit(body, "", fixed = TRUE)[[1]]
  out <- character(0)
  i <- 1L
  n <- length(chars)
  while (i <= n) {
    ch <- chars[i]
    if (ch != "\\") {
      out[length(out) + 1L] <- ch
      i <- i + 1L
      next
    }
    nxt <- chars[i + 1L]
    simple <- c("\"" = "\"", "\\" = "\\", "/" = "/", "b" = "\b", "f" = "\f",
                "n" = "\n", "r" = "\r", "t" = "\t")
    if (nxt %in% names(simple)) {
      out[length(out) + 1L] <- simple[[nxt]]
      i <- i + 2L
    } else if (nxt == "u") {
      hex <- paste(chars[(i + 2L):(i + 5L)], collapse = "")
      if (!grepl("^[0-9A-Fa-f]{4}$", hex)) stop("bad \\u escape in a JSON string", call. = FALSE)
      code <- strtoi(hex, 16L)
      if (code >= 0xD800 && code <= 0xDFFF) stop("surrogate escape in a JSON string is not handled", call. = FALSE)
      out[length(out) + 1L] <- intToUtf8(code)
      i <- i + 6L
    } else {
      stop("unknown escape in a JSON string", call. = FALSE)
    }
  }
  paste(out, collapse = "")
}

json_parse <- function(text) {
  toks <- json_tokens(text)
  st <- new.env(parent = emptyenv())
  st$pos <- 1L
  ntok <- length(toks)
  peek <- function() if (st$pos <= ntok) toks[st$pos] else stop("JSON ends too early", call. = FALSE)
  take <- function() { tk <- peek(); st$pos <- st$pos + 1L; tk }
  expect <- function(sym) {
    tk <- take()
    if (tk != sym) stop(sprintf("JSON: expected '%s' but found '%s'", sym, tk), call. = FALSE)
  }
  value <- function() {
    tk <- take()
    if (tk == "{") {
      res <- list()
      if (peek() == "}") { take(); return(res) }
      repeat {
        ktok <- take()
        if (substr(ktok, 1L, 1L) != "\"") stop("JSON: object key is not a string", call. = FALSE)
        key <- json_decode_string(ktok)
        if (key %in% names(res)) stop(sprintf("JSON: duplicate key '%s'", key), call. = FALSE)
        expect(":")
        res[[key]] <- value()
        sep <- take()
        if (sep == "}") break
        if (sep != ",") stop(sprintf("JSON: expected ',' or '}' but found '%s'", sep), call. = FALSE)
      }
      return(res)
    }
    if (tk == "[") {
      res <- list()
      if (peek() == "]") { take(); return(res) }
      repeat {
        res[[length(res) + 1L]] <- value()
        sep <- take()
        if (sep == "]") break
        if (sep != ",") stop(sprintf("JSON: expected ',' or ']' but found '%s'", sep), call. = FALSE)
      }
      return(res)
    }
    if (substr(tk, 1L, 1L) == "\"") return(json_decode_string(tk))
    if (tk == "true") return(TRUE)
    if (tk == "false") return(FALSE)
    if (tk == "null") return(json_null)
    if (grepl("^-?[0-9]", tk)) return(as.numeric(tk))
    stop(sprintf("JSON: cannot understand '%s'", tk), call. = FALSE)
  }
  res <- value()
  if (st$pos <= ntok) stop("JSON: text after the end of the document", call. = FALSE)
  res
}

read_json_file <- function(path) {
  if (!file.exists(path)) stop(sprintf("file not found: %s", path), call. = FALSE)
  size <- file.info(path)$size
  raw <- readChar(path, nchars = size, useBytes = TRUE)
  json_parse(raw)
}

# ----------------------------------------------------------------- the model

pcm_probs <- function(thetas, thresholds) {
  # thresholds: 8 numbers. Returns a matrix, one row per theta, nine columns (categories 0..8).
  cum <- c(0, cumsum(thresholds))
  z <- outer(thetas, 0:8) - matrix(cum, nrow = length(thetas), ncol = 9L, byrow = TRUE)
  zmax <- apply(z, 1L, max)
  lse <- zmax + log(rowSums(exp(z - zmax)))
  exp(z - lse)
}

# ------------------------------------------------------------- inputs to cells

arg_value <- function(args, name, default) {
  hit <- which(args == name)
  if (length(hit) == 0L) return(default)
  if (length(hit) > 1L || hit[1L] == length(args)) stop(sprintf("option %s needs one value", name), call. = FALSE)
  args[hit[1L] + 1L]
}

as_number <- function(x, what) {
  if (!is.numeric(x) || length(x) != 1L || !is.finite(x)) stop(sprintf("%s is not a finite number", what), call. = FALSE)
  x
}

build_cells <- function(steps_doc, table_doc) {
  if (!identical(steps_doc$schema, "aim.deploy.step_values.v2")) {
    stop("step file: unexpected schema", call. = FALSE)
  }
  if (!is.character(table_doc$schema) || !startsWith(table_doc$schema, "xlnc.aim_deploy.published_severity_table.")) {
    stop("table: unexpected schema", call. = FALSE)
  }
  records <- NULL
  for (rel in table_doc$calibrations$releases) {
    if (!is.null(rel[["rows"]]) && identical(rel[["release_label"]], "Cal-2027.01")) {
      if (!is.null(records)) stop("table: more than one Cal-2027.01 release with rows", call. = FALSE)
      records <- rel[["rows"]]
    }
  }
  if (is.null(records)) stop("table: no Cal-2027.01 records found", call. = FALSE)
  cells <- list()
  seen <- character(0)
  for (rec in records) {
    if (!isTRUE(rec$seatable)) next
    id <- rec$identity
    ent <- steps_doc$identities[[id]]
    if (is.null(ent)) stop(sprintf("step file has no identity for level %s rank %s", rec$order, rec$rank_within_order), call. = FALSE)
    s <- unlist(ent$steps)
    if (!is.numeric(s) || length(s) != 8L || !all(is.finite(s))) stop("step file: a steps entry is not 8 finite numbers", call. = FALSE)
    level <- as_number(rec$order, "level")
    rank <- rec$rank_within_order
    if (is_json_null(rank)) stop("table: a seatable record has no rank_within_order", call. = FALSE)
    rank <- as_number(rank, "rank_within_order")
    b <- as_number(rec$severity_logit, "severity_logit")
    key <- paste(level, rank)
    if (key %in% seen) stop(sprintf("table: level %s rank %s appears twice", level, rank), call. = FALSE)
    seen <- c(seen, key)
    cells[[length(cells) + 1L]] <- list(level = level, rank = rank, thresholds = s - mean(s) + b)
  }
  if (length(cells) == 0L) stop("table: no seatable record", call. = FALSE)
  ord <- order(vapply(cells, function(c) c$level, numeric(1)), vapply(cells, function(c) c$rank, numeric(1)))
  cells[ord]
}

probability_table <- function(cells, thetas) {
  parts <- vector("list", length(cells))
  for (i in seq_along(cells)) {
    cell <- cells[[i]]
    p <- pcm_probs(thetas, cell$thresholds)
    parts[[i]] <- data.frame(
      level = cell$level, rank = cell$rank,
      theta = rep(thetas, times = 9L),
      category = rep(0:8, each = length(thetas)),
      probability = as.vector(p)
    )
  }
  do.call(rbind, parts)
}

cell_key <- function(df) sprintf("%d|%d|%.1f|%d", as.integer(df$level), as.integer(df$rank), df$theta, as.integer(df$category))

compare_with_engine <- function(ours, engine_path, abs_limit, rel_limit) {
  eng <- read.csv(engine_path, stringsAsFactors = FALSE)
  need <- c("level", "rank", "theta", "category", "probability")
  if (!all(need %in% names(eng))) stop("engine CSV needs the columns level,rank,theta,category,probability", call. = FALSE)
  if (anyNA(eng[, need])) stop("engine CSV holds an empty or non-numeric value", call. = FALSE)
  kours <- cell_key(ours)
  keng <- cell_key(eng)
  if (anyDuplicated(keng)) stop("engine CSV repeats a key", call. = FALSE)
  if (!setequal(kours, keng)) {
    stop(sprintf("the two sides do not cover the same keys (%d here, %d in the engine CSV, %d in common)",
                 length(kours), length(keng), length(intersect(kours, keng))), call. = FALSE)
  }
  q <- eng$probability[match(kours, keng)]
  p <- ours$probability
  absd <- abs(p - q)
  denom <- pmax(p, q)
  reld <- ifelse(denom > 0, absd / denom, 0)
  ia <- which.max(absd)
  ir <- which.max(reld)
  where <- function(i) sprintf("level %d, rank %d, theta %.1f, category %d", as.integer(ours$level[i]), as.integer(ours$rank[i]), ours$theta[i], as.integer(ours$category[i]))
  cat(sprintf("cells compared: %d\n", nrow(unique(ours[, c("level", "rank")]))))
  cat(sprintf("thetas per cell: %d\n", length(unique(ours$theta))))
  cat(sprintf("probabilities compared: %d\n", length(p)))
  cat(sprintf("largest absolute difference: %.3e at %s\n", absd[ia], where(ia)))
  cat(sprintf("largest relative difference: %.3e at %s\n", reld[ir], where(ir)))
  cat(sprintf("smallest probability on the grid: %.3e\n", min(pmin(p, q))))
  ok <- absd[ia] <= abs_limit && reld[ir] <= rel_limit
  cat(sprintf("limits: absolute %.0e, relative %.0e\n", abs_limit, rel_limit))
  cat(if (ok) "RESULT: PASS\n" else "RESULT: FAIL\n")
  ok
}

main <- function() {
  args <- commandArgs(trailingOnly = TRUE)
  known <- c("--steps", "--table", "--engine", "--out", "--abs-limit", "--rel-limit")
  flags <- args[seq_along(args) %% 2L == 1L]
  if (length(args) %% 2L != 0L || !all(flags %in% known)) {
    stop("usage: reference_model.R [--steps FILE] [--table FILE] [--engine FILE] [--out FILE] [--abs-limit X] [--rel-limit X]", call. = FALSE)
  }
  steps_path <- arg_value(args, "--steps", "data/step_values_cal_2027_01.json")
  table_path <- arg_value(args, "--table", "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json")
  engine_path <- arg_value(args, "--engine", NA_character_)
  out_path <- arg_value(args, "--out", NA_character_)
  abs_limit <- as.numeric(arg_value(args, "--abs-limit", "1e-12"))
  rel_limit <- as.numeric(arg_value(args, "--rel-limit", "1e-10"))
  if (!is.finite(abs_limit) || !is.finite(rel_limit)) stop("a limit is not a number", call. = FALSE)

  cells <- build_cells(read_json_file(steps_path), read_json_file(table_path))
  thetas <- seq(-6, 6, by = 0.5)
  ours <- probability_table(cells, thetas)

  if (!is.na(engine_path)) {
    ok <- compare_with_engine(ours, engine_path, abs_limit, rel_limit)
    if (!is.na(out_path)) write_csv(ours, out_path)
    if (!ok) quit(save = "no", status = 1L)
  } else if (!is.na(out_path)) {
    write_csv(ours, out_path)
  } else {
    write_csv(ours, stdout())
  }
}

write_csv <- function(df, dest) {
  lines <- c("level,rank,theta,category,probability",
             sprintf("%d,%d,%.1f,%d,%.17g", as.integer(df$level), as.integer(df$rank), df$theta, as.integer(df$category), df$probability))
  writeLines(lines, dest)
}

main()
