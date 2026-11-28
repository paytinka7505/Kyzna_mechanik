import json
import math
import re
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from app.config import Settings
from app.domain import ToolError
from app.rag.engine_map import GROUP_MANUALS, engine_group

TOKEN_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9]+(?:[.-][0-9]+)?", re.UNICODE)
STOP = {
    "и", "в", "во", "на", "по", "для", "как", "что", "это", "при", "не", "из",
    "the", "a", "an", "какой", "какая", "какое", "какие", "можно", "ли", "нужно",
    "сделать", "проверка", "проверить", "расскажи", "покажи", "есть",
}
OUT_OF_SCOPE_TERMS = {
    "цена", "стоимость", "стоимости", "поставщик", "поставщика", "поставщиком",
    "прогноз", "прогнозу", "марс", "марса",
}
OUT_OF_SCOPE_PHRASES = ("сколько стоит", "на складе", "в наличии", "купить", "заказать")
QUERY_EXPANSIONS = {
    "холостом": {"холостого"}, "ходу": {"хода"}, "оборотах": {"вращения", "частоты"},
    "затяжки": {"затянуть", "затянуться"}, "момент": {"моментом"},
    "проверки": {"проверка"}, "ремонт": {"ремонту"}, "заменить": {"замена"},
    "турбины": {"турбокомпрессора", "ткр"}, "турбина": {"турбокомпрессор", "ткр"},
    "турбокомпрессор": {"турбокомпрессора", "ткр"}, "осмотр": {"осмотреть", "осмотра"},
    "клапанов": {"клапанного"}, "цепи": {"цепь"}, "масло": {"масла"},
}


def tokenize(text: str) -> list[str]:
    return [t.lower().replace("ё", "е") for t in TOKEN_RE.findall(text)]


def significant(text: str) -> set[str]:
    return {t for t in tokenize(text) if len(t) > 1 and t not in STOP}


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class ManualRetriever:
    """Engine-isolated hybrid retrieval. Neural models are optional and lazy-loaded."""

    def __init__(self, settings: Settings):
        self.settings = settings
        index_file = settings.index_path / "chunks.jsonl"
        self.demo_mode = False
        if not index_file.exists():
            if not settings.allow_demo_kb:
                raise ToolError("INDEX_NOT_READY", f"RAG-индекс не найден: {index_file}")
            index_file = Path("data/demo_kb/chunks.jsonl")
            self.demo_mode = True
        self.index_file = index_file
        self.chunks = []
        with index_file.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    self.chunks.append(json.loads(line))
        if not self.chunks:
            raise ToolError("INDEX_NOT_READY", "RAG-индекс пуст")
        self.by_id = {c["chunk_id"]: c for c in self.chunks}
        self._by_group: dict[str, list[dict]] = defaultdict(list)
        for chunk in self.chunks:
            self._by_group[chunk["engine_group"]].append(chunk)
        self._bm25: dict[str, BM25Okapi] = {}
        self._tokens: dict[str, list[list[str]]] = {}
        for group, chunks in self._by_group.items():
            tokens = [tokenize(c["text"] + " " + c.get("section", "")) for c in chunks]
            self._tokens[group] = tokens
            self._bm25[group] = BM25Okapi(tokens)
        self._evidence: dict[str, set[str]] = defaultdict(set)
        self._embedding = None
        self._reranker = None
        self._model_lock = threading.Lock()
        self._embeddings = self._load_embeddings(index_file.parent / "embeddings.npy")

    def _load_embeddings(self, path: Path) -> np.ndarray | None:
        if not path.exists():
            return None
        matrix = np.load(path)
        return matrix if len(matrix) == len(self.chunks) else None

    def _get_embedding_model(self):
        if self._embedding is not None:
            return self._embedding
        with self._model_lock:
            if self._embedding is None:
                from sentence_transformers import SentenceTransformer
                self._embedding = SentenceTransformer(self.settings.embedding_model)
        return self._embedding

    def _get_reranker(self):
        if not self.settings.reranker_model:
            return None
        if self._reranker is not None:
            return self._reranker
        with self._model_lock:
            if self._reranker is None:
                from sentence_transformers import CrossEncoder
                self._reranker = CrossEncoder(self.settings.reranker_model)
        return self._reranker

    def search(self, engine: str, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        try:
            group = engine_group(engine)
        except ValueError as exc:
            raise ToolError("ENGINE_NOT_INDEXED", str(exc)) from exc
        chunks = self._by_group.get(group, [])
        if not chunks:
            raise ToolError("ENGINE_NOT_INDEXED", f"Для двигателя {engine} нет индекса")
        q_significant = significant(query)
        if not q_significant:
            raise ToolError("LOW_RELEVANCE", "Уточните предметный вопрос к руководству")
        if q_significant & OUT_OF_SCOPE_TERMS or any(
            phrase in query.lower() for phrase in OUT_OF_SCOPE_PHRASES
        ):
            raise ToolError(
                "OUT_OF_SCOPE",
                "Вопрос вне базы руководств: цены, остатки и прогнозы отказов не предоставляются",
            )
        variants = {token: {token, *QUERY_EXPANSIONS.get(token, set())} for token in q_significant}
        q_tokens = sorted({variant for values in variants.values() for variant in values})
        bm_scores = np.asarray(self._bm25[group].get_scores(q_tokens), dtype=float)
        max_bm = float(bm_scores.max()) if len(bm_scores) else 0.0
        lexical = bm_scores / max_bm if max_bm > 0 else bm_scores
        chunk_terms = [significant(c["text"] + " " + c.get("section", "")) for c in chunks]
        coverage = np.asarray([
            sum(bool(variants[token] & terms) for token in q_significant) / len(q_significant)
            for terms in chunk_terms
        ])
        base = 0.30 * lexical + 0.70 * coverage
        if {"момент", "затяжки"} <= q_significant:
            boosts = np.asarray([
                0.12 if "момент" in c.get("section", "").lower() and "затяж" in c.get("section", "").lower() else 0.0
                for c in chunks
            ])
            base = base + boosts
        if "порядок" in q_significant and "затяжки" in q_significant:
            boosts = np.asarray([
                0.10 if any(word in c["text"].lower() for word in ("очередност", "последовательност")) else 0.0
                for c in chunks
            ])
            base = base + boosts
        coverage_threshold = min(self.settings.rag_min_coverage, 0.30, 2 / len(q_significant))
        if len(q_significant) > 1 and float(coverage.max(initial=0.0)) < coverage_threshold:
            raise ToolError(
                "LOW_RELEVANCE",
                f"В руководствах для {engine} нет фрагмента с достаточным покрытием вопроса",
            )
        bm_rank = list(np.argsort(-bm_scores)[:30])

        dense_rank: list[int] = []
        if self._embeddings is not None:
            try:
                model = self._get_embedding_model()
                qv = model.encode(["query: " + query], normalize_embeddings=True)[0]
                ids = [self.chunks.index(c) for c in chunks]
                sims = self._embeddings[ids] @ qv
                dense_rank = [ids[i] for i in np.argsort(-sims)[:30]]
                # Convert global chunk indexes to group-local indexes.
                global_to_local = {self.chunks.index(c): i for i, c in enumerate(chunks)}
                dense_rank = [global_to_local[i] for i in dense_rank]
            except (ImportError, RuntimeError, OSError):
                dense_rank = []

        rrf: dict[int, float] = defaultdict(float)
        for rank, idx in enumerate(bm_rank):
            rrf[int(idx)] += 1.0 / (60 + rank + 1)
        for rank, idx in enumerate(dense_rank):
            rrf[int(idx)] += 1.0 / (60 + rank + 1)
        candidates = sorted(rrf, key=lambda i: rrf[i], reverse=True)[:20]
        # BM25 alone can miss a page with all required words in a different word form.
        candidates.extend(int(i) for i in np.argsort(-coverage)[:20])
        candidates = list(dict.fromkeys(candidates))
        if not candidates:
            candidates = list(np.argsort(-base)[:20])

        reranker = self._get_reranker()
        rerank_scores: dict[int, float] = {}
        if reranker is not None and candidates:
            pairs = [[query, chunks[i]["text"]] for i in candidates]
            raw = reranker.predict(pairs)
            for idx, value in zip(candidates, raw):
                rerank_scores[idx] = float(1 / (1 + math.exp(-float(value))))

        ranked = sorted(
            candidates,
            key=lambda i: rerank_scores.get(i, float(base[i])),
            reverse=True,
        )
        results = []
        seen = set()
        for idx in ranked:
            score = min(1.0, rerank_scores.get(idx, float(base[idx])))
            if score < self.settings.rag_min_score:
                continue
            chunk = chunks[idx]
            identity = (chunk["document"], chunk["pdf_page"], chunk["text"])
            if identity in seen:
                continue
            seen.add(identity)
            results.append({
                "chunk_id": chunk["chunk_id"],
                "manual": chunk["document"],
                "pdf_page": chunk["pdf_page"],
                "section": chunk.get("section", ""),
                "excerpt": chunk["text"][:1600],
                "score": round(score, 4),
                "coverage": round(float(coverage[idx]), 4),
                "source_kind": chunk.get("source_kind", "text"),
                "needs_visual_verification": bool(chunk.get("needs_visual_verification", False)),
                "demo": bool(chunk.get("demo", False)),
            })
            if len(results) >= min(top_k, self.settings.rag_top_k):
                break
        # A tightening procedure and its numbered figure often occupy adjacent PDF pages.
        for item in list(results):
            text = item["excerpt"].lower()
            if "затяж" not in text or "рисун" not in text:
                continue
            if len(results) >= min(top_k, self.settings.rag_top_k):
                results.pop()
            next_chunk = next(
                (c for c in chunks
                 if c["document"] == item["manual"] and int(c["pdf_page"]) == int(item["pdf_page"]) + 1),
                None,
            )
            if next_chunk and all(c["chunk_id"] != next_chunk["chunk_id"] for c in results):
                results.append({
                    "chunk_id": next_chunk["chunk_id"], "manual": next_chunk["document"],
                    "pdf_page": next_chunk["pdf_page"], "section": next_chunk.get("section", ""),
                    "excerpt": next_chunk["text"][:1600], "score": item["score"],
                    "coverage": item["coverage"], "source_kind": next_chunk.get("source_kind", "text"),
                    "needs_visual_verification": bool(next_chunk.get("needs_visual_verification", False)),
                    "demo": bool(next_chunk.get("demo", False)), "continuation": True,
                })
        if not results:
            raise ToolError(
                "LOW_RELEVANCE",
                f"В руководствах для {engine} подтверждённый ответ не найден",
            )
        return results

    def register_evidence(self, conversation_id: str, chunks: list[dict[str, Any]]) -> None:
        self._evidence[conversation_id].update(c["chunk_id"] for c in chunks)

    def evidence_text(self, conversation_id: str, chunk_ids: list[str]) -> str:
        return "\n".join(
            self.by_id[cid]["text"] for cid in chunk_ids
            if cid in self._evidence.get(conversation_id, set()) and cid in self.by_id
        )

    @staticmethod
    def is_procedure_chunk(chunk: dict[str, Any]) -> bool:
        section = str(chunk.get("section", "")).lower()
        if any(marker in section for marker in ("содержание", "оглавление", "продолжение таблицы")):
            return False
        if chunk.get("source_kind") == "verified_procedure":
            return True
        text = str(chunk.get("text") or chunk.get("excerpt") or "").lower()
        markers = (
            "проверить", "осмотреть", "заменить", "отрегулировать", "промыть",
            "очистить", "снять", "установить", "затянуть", "отремонтировать", "устранить",
        )
        return any(marker in text for marker in markers)

    def validate_reference(
        self, conversation_id: str, engine: str, chunk_id: str, manual: str, pdf_page: int
    ) -> dict[str, Any]:
        if chunk_id not in self._evidence.get(conversation_id, set()):
            raise ToolError(
                "NO_VALID_REFERENCES",
                "Ссылка не была получена поиском в текущем диалоге",
            )
        chunk = self.by_id.get(chunk_id)
        if not chunk:
            raise ToolError("NO_VALID_REFERENCES", "Ссылка отсутствует в индексе")
        if chunk["engine_group"] != engine_group(engine):
            raise ToolError("FOREIGN_ENGINE_REFERENCE", "Ссылка относится к другому двигателю")
        if chunk.get("needs_visual_verification", False):
            raise ToolError(
                "UNVERIFIED_REFERENCE",
                "OCR-фрагмент требует визуальной сверки с PDF перед использованием в заявке",
            )
        if chunk["document"] != manual or int(chunk["pdf_page"]) != int(pdf_page):
            raise ToolError("NO_VALID_REFERENCES", "Документ или PDF-страница не совпадают с индексом")
        if manual not in GROUP_MANUALS[engine_group(engine)]:
            raise ToolError("FOREIGN_ENGINE_REFERENCE", "Документ не разрешён для этого двигателя")
        if not self.is_procedure_chunk(chunk):
            raise ToolError(
                "NO_APPLICABLE_PROCEDURE",
                "Ссылка указывает на оглавление, таблицу или общий раздел, а не на процедуру "
                "проверки/ремонта этого узла. Заявка без применимой процедуры не создаётся.",
            )
        return chunk

    @staticmethod
    def _numeric_key(value: str) -> str:
        text = value.lower().replace("ё", "е")
        text = text.replace("²", "2").replace("³", "3").replace("¹", "1").replace("⁻", "-")
        text = text.replace("º", "°").replace("˚", "°")
        text = re.sub(r"\bот\s+", "", text)
        text = re.sub(r"\s+до\s+", "-", text)
        text = text.replace("…", "-")
        text = re.sub(r"[–—−]", "-", text)
        text = text.replace("·", "").replace("×", "").replace("x", "")
        text = text.replace(",", ".")
        return re.sub(r"\s+", "", text)

    def verify_operations(self, conversation_id: str, chunk_ids: list[str], operations: list[str]) -> None:
        evidence = self._numeric_key(
            normalize_space(self.evidence_text(conversation_id, chunk_ids))
        )
        number_with_unit = re.compile(
            r"(?P<value>\d+(?:[.,]\d+)?(?:\s*(?:[-–—−…]|до)\s*\d+(?:[.,]\d+)?)?)\s*"
            r"(?P<unit>Н\s*[·×x]?\s*м|кгс\s*[·×x]?\s*м|кгс/см[²2]|"
            r"МПа|кПа|Па|мм|см|°С|%|мин-1|мин⁻¹|об/мин|л/мин|кВт|Вт|кг|г)",
            re.IGNORECASE,
        )
        for operation in operations:
            for match in number_with_unit.finditer(operation):
                value = self._numeric_key(match.group(0))
                if value in evidence:
                    continue
                number_key = self._numeric_key(match.group("value"))
                unit_key = self._numeric_key(match.group("unit"))
                numbers = set(re.findall(r"\d+(?:\.\d+)?", number_key))
                found = False
                for unit_match in re.finditer(re.escape(unit_key), evidence):
                    context = evidence[max(0, unit_match.start() - 24):unit_match.start()]
                    nearby = set(re.findall(r"\d+(?:\.\d+)?", context))
                    if numbers and numbers <= nearby:
                        found = True
                        break
                if not found:
                    raise ToolError(
                        "UNVERIFIED_OPERATION",
                        f"Норматив «{match.group(0)}» отсутствует в найденном фрагменте",
                    )

    def public_quote(self, chunk_id: str) -> str:
        text = normalize_space(self.by_id[chunk_id]["text"])
        return text[: self.settings.public_quote_max_chars]
