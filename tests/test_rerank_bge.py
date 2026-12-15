from rag.rerank_bge import BgeReranker
from rag.retrieve import Hit


class FakeEncoder:
    def predict(self, pairs, batch_size):
        return [{"best": 0.9, "tie-a": 0.5, "tie-b": 0.5}.get(text, 0.1) for _, text in pairs]


def test_bge_order_keeps_rrf_order_on_ties():
    reranker = BgeReranker()
    reranker.encoder = FakeEncoder()
    hits = [Hit(i, text, {"page": 1}, 1, "x.pdf", None, None, 0) for i, text in
            enumerate(["low", "tie-a", "best", "tie-b"])]
    ranked = reranker.rerank("q", hits)
    assert [hit.text for hit in ranked] == ["best", "tie-a", "tie-b", "low"]
    assert [hit.rerank_rank for hit in ranked] == [1, 2, 3, 4]
    assert reranker.rerank("q", []) == []
