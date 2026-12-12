from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

# Common academic/English stopwords to filter out noise during semantic & keyword scoring
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can",
    "could", "did", "do", "does", "doing", "done", "for", "from", "had", "has",
    "have", "having", "he", "her", "here", "hers", "him", "his", "how", "i",
    "if", "in", "into", "is", "it", "its", "just", "may", "might", "more",
    "most", "must", "my", "no", "not", "of", "on", "only", "or", "other",
    "our", "ours", "out", "over", "should", "so", "some", "such", "than",
    "that", "the", "their", "theirs", "them", "then", "there", "these", "they",
    "this", "those", "through", "to", "too", "under", "up", "very", "was",
    "we", "were", "what", "when", "where", "which", "while", "who", "whom",
    "why", "will", "with", "would", "you", "your", "yours",
}


def _light_stem(token: str) -> str:
    """Lightweight deterministic stemmer for English academic vocabulary."""
    w = token.lower()
    if len(w) <= 3:
        return w
    for suffix in ("ational", "tional", "ization", "fulness", "ousness", "iveness", "ements", "ement", "ation", "ities", "ness", "ment", "able", "ible", "ing", "ied", "ies", "ion", "ers", "ed", "es", "ly", "s"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            if suffix in ("ies", "ied"):
                return w[:-3] + "y"
            return w[: -len(suffix)]
    return w


def _tokenize_with_spans(text: str) -> list[tuple[str, int, int]]:
    """Return [(lowercase_token, start_idx, end_idx), ...] for word tokens."""
    return [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9]+", text)]


def _content_unigrams_and_bigrams(text: str) -> tuple[list[str], list[str]]:
    tokens = [t for t, _, _ in _tokenize_with_spans(text) if t not in STOPWORDS and len(t) > 1]
    stems = [_light_stem(t) for t in tokens]
    bigrams = [f"{stems[i]}_{stems[i + 1]}" for i in range(len(stems) - 1)]
    return stems, bigrams


def _cosine_counter(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    dot = sum(a[k] * b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


@dataclass
class EvaluationOutput:
    semantic_score: float
    keyword_score: float
    matched_keywords: list[str]
    missing_keywords: list[str]
    highlighted_spans: list[dict[str, Any]]
    ai_suggested_score: float
    engine_used: str


class NLPEvaluationEngine:
    """
    Decoupled NLP evaluation engine implementing SRS FR-5, FR-6, FR-7 & Section 6.3.
    Uses Sentence-BERT (`sentence-transformers`) when configured and available,
    falling back seamlessly to a deterministic stem/n-gram cosine similarity engine.
    """

    def __init__(self, mode: str | None = None, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.requested_mode = (mode or os.getenv("NLP_ENGINE_MODE", "auto")).lower()
        self.model_name = model_name
        self._st_model = None
        self._st_util = None
        self.active_mode = "lightweight"

        if self.requested_mode in ("auto", "transformer"):
            try:
                from sentence_transformers import SentenceTransformer, util  # type: ignore

                self._st_model = SentenceTransformer(self.model_name)
                self._st_util = util
                self.active_mode = f"sentence-transformers:{self.model_name}"
            except Exception:
                if self.requested_mode == "transformer":
                    raise
                self.active_mode = "lightweight-semantic-tfidf"

    def _compute_semantic_similarity(self, student_answer: str, model_answer: str) -> float:
        if not student_answer.strip() or not model_answer.strip():
            return 0.0

        if self._st_model is not None and self._st_util is not None:
            emb = self._st_model.encode([student_answer, model_answer], convert_to_tensor=True)
            sim = float(self._st_util.cos_sim(emb[0], emb[1]).item())
            return round(max(0.0, min(1.0, sim)), 4)

        # Lightweight deterministic semantic similarity combining unigram cosine, concept coverage, and bigram overlap
        uni_s, bi_s = _content_unigrams_and_bigrams(student_answer)
        uni_m, bi_m = _content_unigrams_and_bigrams(model_answer)
        if not uni_s or not uni_m:
            return 0.0

        uni_cos = _cosine_counter(Counter(uni_s), Counter(uni_m))
        bi_cos = _cosine_counter(Counter(bi_s), Counter(bi_m)) if bi_s and bi_m else 0.0
        model_set = set(uni_m)
        student_set = set(uni_s)
        coverage = len(model_set & student_set) / max(1, len(model_set))

        blended = 0.70 * uni_cos + 0.25 * coverage + 0.05 * bi_cos
        return round(max(0.0, min(1.0, blended)), 4)

    def _match_keywords(
        self, student_answer: str, keywords: list[str]
    ) -> tuple[float, list[str], list[str], list[dict[str, Any]]]:
        cleaned_keywords = [kw.strip() for kw in keywords if kw and kw.strip()]
        if not cleaned_keywords:
            return 1.0, [], [], []

        if not student_answer.strip():
            return 0.0, [], cleaned_keywords, []

        lower_answer = student_answer.lower()
        tokens_with_spans = _tokenize_with_spans(student_answer)
        stemmed_tokens = [(_light_stem(tok), start, end) for tok, start, end in tokens_with_spans]

        matched: list[str] = []
        missing: list[str] = []
        spans: list[dict[str, Any]] = []

        for kw in cleaned_keywords:
            kw_lower = kw.lower()
            # 1. Exact phrase/word boundary check
            exact_pattern = re.compile(rf"(?<!\w){re.escape(kw_lower)}(?!\w)")
            exact_matches = list(exact_pattern.finditer(lower_answer))
            if exact_matches:
                matched.append(kw)
                for m in exact_matches:
                    spans.append(
                        {
                            "keyword": kw,
                            "matched_text": student_answer[m.start() : m.end()],
                            "start": m.start(),
                            "end": m.end(),
                            "match_type": "exact",
                        }
                    )
                continue

            # 2. Contextual / stemmed phrase check (SRS 6.3 visual differentiation)
            kw_parts = [p for p, _, _ in _tokenize_with_spans(kw_lower) if p not in STOPWORDS]
            if not kw_parts:
                kw_parts = [p for p, _, _ in _tokenize_with_spans(kw_lower)]
            kw_stems = [_light_stem(p) for p in kw_parts]

            if len(kw_stems) == 1:
                stem_hits = [(s, st, en) for s, st, en in stemmed_tokens if s == kw_stems[0]]
                if stem_hits:
                    matched.append(kw)
                    for _, st, en in stem_hits:
                        spans.append(
                            {
                                "keyword": kw,
                                "matched_text": student_answer[st:en],
                                "start": st,
                                "end": en,
                                "match_type": "contextual",
                            }
                        )
                    continue
            elif len(kw_stems) > 1:
                # Check if all keyword stems appear within a small window in order or proximity
                student_stem_set = {s for s, _, _ in stemmed_tokens}
                if all(ks in student_stem_set for ks in kw_stems):
                    first_hit = next(((st, en) for s, st, en in stemmed_tokens if s == kw_stems[0]), None)
                    last_hit = next(((st, en) for s, st, en in stemmed_tokens if s == kw_stems[-1]), None)
                    matched.append(kw)
                    if first_hit and last_hit:
                        start_idx = min(first_hit[0], last_hit[0])
                        end_idx = max(first_hit[1], last_hit[1])
                        if end_idx - start_idx <= 120:
                            spans.append(
                                {
                                    "keyword": kw,
                                    "matched_text": student_answer[start_idx:end_idx],
                                    "start": start_idx,
                                    "end": end_idx,
                                    "match_type": "contextual",
                                }
                            )
                    continue

            missing.append(kw)

        keyword_score = round(len(matched) / len(cleaned_keywords), 4)
        spans.sort(key=lambda item: (item["start"], item["end"]))
        return keyword_score, matched, missing, spans

    def evaluate(
        self,
        student_answer: str,
        model_answer: str,
        keywords: list[str],
        max_marks: float,
        semantic_weight: float = 0.7,
        keyword_weight: float = 0.3,
    ) -> EvaluationOutput:
        if not student_answer or not student_answer.strip():
            cleaned_kw = [k.strip() for k in keywords if k and k.strip()]
            return EvaluationOutput(
                semantic_score=0.0,
                keyword_score=0.0,
                matched_keywords=[],
                missing_keywords=cleaned_kw,
                highlighted_spans=[],
                ai_suggested_score=0.0,
                engine_used=self.active_mode,
            )

        total_w = semantic_weight + keyword_weight
        if total_w <= 0:
            norm_sem_w, norm_kw_w = 0.7, 0.3
        else:
            norm_sem_w = semantic_weight / total_w
            norm_kw_w = keyword_weight / total_w

        semantic_score = self._compute_semantic_similarity(student_answer, model_answer)
        keyword_score, matched, missing, spans = self._match_keywords(student_answer, keywords)

        # If no mandatory keywords were specified for a question, rely 100% on semantic score
        if not [k for k in keywords if k and k.strip()]:
            combined_ratio = semantic_score
        else:
            combined_ratio = (norm_sem_w * semantic_score) + (norm_kw_w * keyword_score)

        suggested = round(max(0.0, min(max_marks, max_marks * combined_ratio)), 2)

        return EvaluationOutput(
            semantic_score=semantic_score,
            keyword_score=keyword_score,
            matched_keywords=matched,
            missing_keywords=missing,
            highlighted_spans=spans,
            ai_suggested_score=suggested,
            engine_used=self.active_mode,
        )
