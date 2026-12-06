"""C3 Day 1: compare candidate embedding models on the hand-labelled retrieval set.

Usage:
    python scripts/compare_embedding_models.py                  # real run, both models
    python scripts/compare_embedding_models.py --validate-only  # check the fixture, no model
    python scripts/compare_embedding_models.py --dry-run        # pipeline check ONLY, fake vectors
    python scripts/compare_embedding_models.py --fill-report [--select MODEL --reason "..."]
                                                                # fill the report from the saved results

A --dry-run uses a hashing bag-of-words stand-in. Its numbers say nothing about
real models and must never be used to choose one.

This script does NOT implement SentenceTransformerEmbedder, find_relevant or
ensure_embeddings (Days 2-3). It only loads models directly to score the test set.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path

import numpy as np

SEED = 42
DEFAULT_MODELS = [
    "sentence-transformers/all-MiniLM-L6-v2",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
]
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "tests" / "fixtures" / "retrieval_labels.json"
DEFAULT_OUT = ROOT / "docs" / "tasks" / "task-6-roles" / "retrieval_model_comparison_results.json"
DEFAULT_REPORT = ROOT / "docs" / "tasks" / "task-6-roles" / "retrieval_model_choice.md"
SWEEP = [round(0.20 + 0.05 * i, 2) for i in range(11)]  # 0.20 .. 0.70


# ---------------------------------------------------------------- text building
def _local_build_embedding_text(decision_text: str, context_paragraph: str) -> str:
    """Same rule as the shared function: join with a blank line, decision text alone if no paragraph."""
    if context_paragraph and context_paragraph.strip():
        return f"{decision_text}\n\n{context_paragraph}"
    return decision_text


try:  # use the shared function once Zeyad's Day 0b is merged and installed
    from decision_mirror.retrieval.embedder import build_embedding_text  # type: ignore
    BUILD_SOURCE = "decision_mirror.retrieval.embedder.build_embedding_text"
except Exception:  # noqa: BLE001
    build_embedding_text = _local_build_embedding_text
    BUILD_SOURCE = "local copy (shared function not importable yet)"


# ---------------------------------------------------------------- dataset
def load_dataset(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    validate(data)
    return data


def validate(data: dict) -> None:
    ids = [d["decision_id"] for d in data["decisions"]]
    cids = [c["context_id"] for c in data["contexts"]]
    assert 15 <= len(ids) <= 20, f"need 15-20 decisions, got {len(ids)}"
    assert 8 <= len(cids) <= 10, f"need 8-10 contexts, got {len(cids)}"
    assert len(set(ids)) == len(ids) and len(set(cids)) == len(cids), "duplicate ids"
    assert {l["context_id"] for l in data["labels"]} == set(cids), "labels must cover every context"
    for lab in data["labels"]:
        listed = [x["decision_id"] for k in ("relevant", "partially_relevant", "hard_negatives") for x in lab[k]]
        assert set(listed) <= set(ids), f"unknown decision id in {lab['context_id']}"
        assert len(listed) == len(set(listed)), f"decision listed twice in {lab['context_id']}"
        for k in ("relevant", "partially_relevant", "hard_negatives"):
            assert all(x["reason"].strip() for x in lab[k]), f"missing reason in {lab['context_id']}"


# ---------------------------------------------------------------- embedders
def set_seeds() -> None:
    random.seed(SEED)
    np.random.seed(SEED)
    try:
        import torch  # type: ignore
        torch.manual_seed(SEED)
    except Exception:  # noqa: BLE001
        pass


class DryRunEmbedder:
    """Hashing bag-of-words. Pipeline check only."""
    name = "DRY-RUN-hashing-bow"
    version = "n/a"
    dim = 384

    def embed(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"\w+", t.lower()):
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(n == 0, 1.0, n)


class STEmbedder:
    def __init__(self, name: str):
        from sentence_transformers import SentenceTransformer  # imported lazily
        import sentence_transformers
        self.name = name
        self.version = sentence_transformers.__version__
        self.model = SentenceTransformer(name)
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, texts):
        return np.asarray(self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)


# ---------------------------------------------------------------- evaluation
def evaluate(embedder, data: dict, k: int = 3) -> dict:
    decisions = data["decisions"]
    d_ids = [d["decision_id"] for d in decisions]
    d_text = [build_embedding_text(d["decision_text"], d["context_paragraph"]) for d in decisions]
    D = embedder.embed(d_text)
    Q = embedder.embed([c["context"] for c in data["contexts"]])
    S = Q @ D.T  # vectors are normalised, so the dot product is cosine similarity

    labels = {l["context_id"]: l for l in data["labels"]}
    per_ctx, rel_scores, hn_scores, other_scores = [], [], [], []
    pair_ok = pair_n = 0
    sweep = {t: {"relevant_returned": 0, "wrong_returned": 0} for t in SWEEP}

    for qi, ctx in enumerate(data["contexts"]):
        lab = labels[ctx["context_id"]]
        rel = {x["decision_id"] for x in lab["relevant"]}
        part = {x["decision_id"] for x in lab["partially_relevant"]}
        hneg = {x["decision_id"] for x in lab["hard_negatives"]}
        wrong = {d for d in d_ids if d not in rel and d not in part}
        scores = {d: float(S[qi, j]) for j, d in enumerate(d_ids)}
        ranked = [d for d, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True) if d not in part]

        rel_scores += [scores[d] for d in rel]
        hn_scores += [scores[d] for d in hneg]
        other_scores += [scores[d] for d in wrong - hneg]
        for r in rel:
            for w in wrong:
                pair_n += 1
                pair_ok += scores[r] > scores[w]
        for t in SWEEP:
            for d, s in scores.items():
                if s >= t:
                    if d in rel:
                        sweep[t]["relevant_returned"] += 1
                    elif d in wrong:
                        sweep[t]["wrong_returned"] += 1

        row = {
            "context_id": ctx["context_id"],
            "top3": [(d, round(scores[d], 3)) for d in ranked[:3]],
            "top1_score": round(scores[ranked[0]], 3),
            "n_relevant": len(rel),
        }
        if rel:
            top = ranked[:k]
            row["precision_at_k"] = len([d for d in top if d in rel]) / k
            row["recall_at_k"] = len([d for d in top if d in rel]) / len(rel)
            first = next(i for i, d in enumerate(ranked, 1) if d in rel)
            row["first_relevant_rank"] = first
            row["reciprocal_rank"] = 1.0 / first
            row["lowest_relevant_score"] = round(min(scores[d] for d in rel), 3)
            row["highest_wrong_score"] = round(max(scores[d] for d in wrong), 3)
        per_ctx.append(row)

    with_rel = [r for r in per_ctx if r["n_relevant"]]
    no_rel = [r for r in per_ctx if not r["n_relevant"]]
    mean = lambda xs: round(float(np.mean(xs)), 4) if xs else None
    return {
        "model": embedder.name,
        "library_version": embedder.version,
        "dim": embedder.dim,
        "k": k,
        "summary": {
            f"precision@{k}": mean([r["precision_at_k"] for r in with_rel]),
            f"recall@{k}": mean([r["recall_at_k"] for r in with_rel]),
            "MRR": mean([r["reciprocal_rank"] for r in with_rel]),
            "pairwise_ranking_accuracy": round(pair_ok / pair_n, 4),
            "mean_score_relevant": mean(rel_scores),
            "mean_score_hard_negative": mean(hn_scores),
            "mean_score_other_wrong": mean(other_scores),
            "contexts_where_lowest_relevant_beats_highest_wrong": sum(
                r["lowest_relevant_score"] > r["highest_wrong_score"] for r in with_rel),
            "contexts_with_relevant": len(with_rel),
            "no_match_contexts_top1_scores": {r["context_id"]: r["top1_score"] for r in no_rel},
        },
        "threshold_sweep_info_only": {str(t): v for t, v in sweep.items()},
        "per_context": per_ctx,
    }



# ---------------------------------------------------------------- report filling
def _replace_block(text: str, tag: str, new: str) -> str:
    start, end = f"<!-- {tag}_START -->", f"<!-- {tag}_END -->"
    i, j = text.index(start) + len(start), text.index(end)
    return text[:i] + "\n" + new.strip() + "\n" + text[j:]


def fill_report(results_path: Path, report_path: Path, select: str | None, reason: str | None) -> None:
    saved = json.loads(results_path.read_text(encoding="utf-8"))
    results = [r for r in saved["results"] if "error" not in r]
    failed = [r for r in saved["results"] if "error" in r]
    if not results:
        raise SystemExit("No successful model results in the file; nothing to report.")
    short = [r["model"].split("/")[-1] for r in results]
    rows = ["| Metric | " + " | ".join(short) + " |", "|---|" + "---|" * len(results)]
    for k in [k for k, v in results[0]["summary"].items() if not isinstance(v, dict)]:
        rows.append(f"| {k} | " + " | ".join(str(r["summary"][k]) for r in results) + " |")
    rows.append("| top-1 score on no-match contexts | " + " | ".join(
        ", ".join(f"{c}={s}" for c, s in r["summary"]["no_match_contexts_top1_scores"].items()) for r in results) + " |")
    rows.append("| wrong matches returned at 0.35 (info only) | " + " | ".join(
        str(r["threshold_sweep_info_only"]["0.35"]["wrong_returned"]) for r in results) + " |")
    rows.append("| library version | " + " | ".join(str(r["library_version"]) for r in results) + " |")
    text = report_path.read_text(encoding="utf-8")
    table = "\n".join(rows)
    if failed:
        table += "\n\nNot run: " + "; ".join(f"{f['model']} ({f['error']})" for f in failed)
    text = _replace_block(text, "RESULTS", table)
    text = text.replace("Status: **comparison script and test set ready; real run NOT yet executed. No model selected yet.**",
                        "Status: **real run executed; see results below.**")
    text = text.replace("**Not run yet.** In the environment where this was prepared, the model weights could not be downloaded (huggingface.co was unreachable and `sentence-transformers` could not be loaded), so there are no results to report. Nothing below is an estimate.",
                        f"Real run, seed {saved['seed']}, text builder: {saved['text_builder']}.")
    if select:
        names = {r["model"] for r in results}
        if select not in names:
            raise SystemExit(f"--select must be one of the models that ran: {sorted(names)}")
        if not reason:
            raise SystemExit("--select needs --reason (why, based on the table).")
        text = _replace_block(text, "SELECTED", f"**{select}**\n\nReason: {reason}")
    report_path.write_text(text, encoding="utf-8")
    print(f"Report updated: {report_path}")

# ---------------------------------------------------------------- reporting
def print_table(results: list[dict], dry: bool) -> None:
    if dry:
        print("\n*** DRY RUN: stand-in vectors, NOT real results. Do not use to choose a model. ***")
    keys = list(results[0]["summary"].keys())
    scalar = [k for k in keys if not isinstance(results[0]["summary"][k], dict)]
    print("\n| Metric | " + " | ".join(r["model"].split("/")[-1] for r in results) + " |")
    print("|---|" + "---|" * len(results))
    for k in scalar:
        print(f"| {k} | " + " | ".join(str(r["summary"][k]) for r in results) + " |")
    print("| no-match top-1 scores | " + " | ".join(
        ", ".join(f"{c}={s}" for c, s in r["summary"]["no_match_contexts_top1_scores"].items()) for r in results) + " |")
    print("\nWrong matches returned at 0.35 (info only; threshold tuning is Day 3):")
    for r in results:
        print(f"  {r['model'].split('/')[-1]}: {r['threshold_sweep_info_only']['0.35']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--validate-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fill-report", action="store_true")
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--select", type=str, default=None)
    ap.add_argument("--reason", type=str, default=None)
    a = ap.parse_args()

    if a.fill_report:
        fill_report(a.out, a.report, a.select, a.reason)
        return 0

    set_seeds()
    data = load_dataset(a.dataset)
    print(f"Dataset OK: {len(data['decisions'])} decisions, {len(data['contexts'])} contexts. "
          f"Text builder: {BUILD_SOURCE}")
    if a.validate_only:
        return 0

    results = []
    if a.dry_run:
        results.append(evaluate(DryRunEmbedder(), data, a.k))
    else:
        for name in a.models:
            try:
                results.append(evaluate(STEmbedder(name), data, a.k))
            except Exception as exc:  # report honestly, never fabricate
                print(f"ERROR: could not run {name}: {type(exc).__name__}: {exc}", file=sys.stderr)
                results.append({"model": name, "error": f"{type(exc).__name__}: {exc}"})
        ok = [r for r in results if "error" not in r]
        if ok:
            print_table(ok, dry=False)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({"seed": SEED, "text_builder": BUILD_SOURCE, "results": results},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nResults written to {a.out}")
        return 0 if len(ok) == len(results) else 1

    print_table(results, dry=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
