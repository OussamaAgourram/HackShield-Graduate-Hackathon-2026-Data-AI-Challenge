"""Contract retrieval: relevance, determinism, and abstention on perils the contract does not mention."""
import pytest

from vericlaim.config import DEFAULT_SETTINGS
from vericlaim.evaluation.run_eval import OUT_OF_CONTRACT, RAG_QUERIES
from vericlaim.rag.contract import parse_clauses


def test_five_clauses_with_stable_ids(index):
    assert [c.clause_id for c in index.clauses] == ["C-01", "C-02", "C-03", "C-04", "C-05"]
    assert all(c.text.strip() and c.title for c in index.clauses)


def test_recall_and_mrr_on_paraphrased_queries(index):
    n = hit1 = 0
    rr = 0.0
    for cid, queries in RAG_QUERIES.items():
        for q in queries:
            res = index.search(q, k=5)
            pos = next((i for i, h in enumerate(res, 1) if h.clause.clause_id == cid), None)
            n += 1
            hit1 += pos == 1
            rr += 1 / pos if pos else 0
    # Regression guard, set just under the measured values (R@1 0.80, MRR 0.87). The benchmark is deliberately hard: many
    # queries are paraphrases with almost no lexical overlap, and the retriever is lexical (BM25 + TF-IDF), so misses are
    # expected and are reported as a limitation, not hidden.
    assert hit1 / n >= 0.75 and rr / n >= 0.85


@pytest.mark.parametrize("q", OUT_OF_CONTRACT)
def test_abstains_on_out_of_contract_perils(index, q):
    top = index.search(q, k=1)
    assert not top or top[0].similarity < DEFAULT_SETTINGS.min_clause_similarity


def test_exclusion_query_with_lexical_overlap_finds_the_exclusion(index):
    assert index.search("mechanical failure without a collision is excluded", 1)[0].clause.clause_id == "C-02"


def test_known_limitation_purely_semantic_paraphrase_can_miss(index):
    """Documented weakness: 'vehicle stopped working although it never hit anything' shares no word with C-02.
    The pipeline does not depend on this query path for the exclusion: eligibility is rule-based (see test_official_cases)."""
    top = index.search("vehicle stopped working although it never hit anything", 1)
    assert not top or top[0].similarity < 0.08 or top[0].clause.clause_id != "C-02"


def test_search_is_deterministic_and_k_is_respected(index):
    a, b = index.search("collision during the policy period", 3), index.search("collision during the policy period", 3)
    assert [h.clause.clause_id for h in a] == [h.clause.clause_id for h in b] and len(a) == 3
    assert all(0.0 <= h.similarity <= 1.0 for h in a)


def test_clause_parser_handles_dash_variants_and_empty_input():
    cs = parse_clauses("## Clause C-01 - Titre\ntexte un\n\n## Clause C-02 – Title\ntext two")
    assert [c.clause_id for c in cs] == ["C-01", "C-02"]
    assert parse_clauses("no clauses here") == []
