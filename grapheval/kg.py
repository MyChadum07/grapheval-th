"""Knowledge Graph construction (networkx) from ClauseFacts + export / statistics."""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

from grapheval import ontology as O
from grapheval.corpus import Corpus
from grapheval.extract import ClauseFacts


def nid(etype: str, name: str) -> str:
    return f"{etype}:{name}"


def build_graph(corpus: Corpus, facts: list[ClauseFacts]) -> nx.MultiDiGraph:
    G = nx.MultiDiGraph()
    for d in corpus.docs.values():
        G.add_node(nid("POLICY", d.doc_id), type="POLICY", label=d.title, category=d.category, doc=d.doc_id)
    for s in corpus.sections.values():
        G.add_node(nid("SECTION", s.id), type="SECTION", label=s.title, doc=s.doc_id,
                   category=corpus.docs[s.doc_id].category)
        G.add_edge(nid("POLICY", s.doc_id), nid("SECTION", s.id), rel="HAS_SECTION")

    ent_docs: dict[str, set] = defaultdict(set)
    for cf in facts:
        cl = nid("CLAUSE", cf.clause_id)
        G.add_node(cl, type="CLAUSE", label=cf.clause_id.split("#")[1], text=cf.text, doc=cf.doc_id,
                   section=cf.section_id, category=cf.category)
        G.add_edge(nid("SECTION", cf.section_id), cl, rel="HAS_CLAUSE")
        for m in cf.mentions:
            e = nid(m["type"], m["canonical"])
            if e not in G:
                cat = O.BENEFIT_CATEGORY.get(m["canonical"], cf.category) if m["type"] == O.BENEFIT else ""
                G.add_node(e, type=m["type"], label=m["canonical"], category=cat, kind=m.get("kind", ""))
            G.add_edge(cl, e, rel="MENTIONS")
            ent_docs[e].add(cf.doc_id)
        for c in cf.conditions:
            e = nid(O.CONDITION, c["canonical"])
            if e not in G:
                G.add_node(e, type=O.CONDITION, label=c["canonical"], category="")
            G.add_edge(cl, e, rel="MENTIONS")
            ent_docs[e].add(cf.doc_id)
        for r in cf.refs:
            if nid("POLICY", r) in G:
                G.add_edge(cl, nid("POLICY", r), rel="REFERS_TO")
                if not G.has_edge(nid("POLICY", cf.doc_id), nid("POLICY", r)):
                    G.add_edge(nid("POLICY", cf.doc_id), nid("POLICY", r), rel="REFERS_TO")
        for t in cf.triples:
            h = nid(t["head_type"], t["head"])
            if t["tail_type"] == O.QUANTITY:
                tl = nid(O.QUANTITY, f"{cf.clause_id}|{t['tail']}")
                G.add_node(tl, type=O.QUANTITY, label=t["tail"], clause=cf.clause_id, category="")
                G.add_edge(cl, tl, rel="MENTIONS")
            elif t["tail_type"] == "POLICY":
                tl = nid("POLICY", t["tail"])
            else:
                tl = nid(t["tail_type"], t["tail"])
            for node, typ, lab in ((h, t["head_type"], t["head"]), (tl, t["tail_type"], t["tail"])):
                if node not in G:
                    G.add_node(node, type=typ, label=lab, category="")
            attrs = {k: v for k, v in t.items() if k not in ("head", "head_type", "tail", "tail_type", "rel")}
            G.add_edge(h, tl, rel=t["rel"], **attrs)
    for e, docs in ent_docs.items():
        G.nodes[e]["n_docs"] = len(docs)
    return G


def clauses_mentioning(G: nx.MultiDiGraph, ent: str) -> list[str]:
    return sorted({u.split(":", 1)[1] for u, _ in G.in_edges(ent) if u.startswith("CLAUSE:")})


def graph_stats(G: nx.MultiDiGraph) -> dict:
    node_types = Counter(d["type"] for _, d in G.nodes(data=True))
    edge_types = Counter(d["rel"] for *_, d in G.edges(data=True))
    semantic = {O.BENEFIT, O.CONCEPT, O.GROUP, O.DOCUMENT, O.AUTHORITY, O.CHANNEL, O.CONDITION}
    bridges = [n for n, d in G.nodes(data=True) if d["type"] in semantic and d.get("n_docs", 0) >= 2]
    cross_refs = sum(1 for u, v, d in G.edges(data=True) if d["rel"] == "REFERS_TO" and u.startswith("POLICY:"))
    ent_nodes = [n for n, d in G.nodes(data=True) if d["type"] in semantic]
    return {
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
        "node_types": dict(node_types),
        "edge_types": dict(edge_types),
        "entities": len(ent_nodes),
        "cross_document_entities": len(bridges),
        "cross_document_references": cross_refs,
        "semantic_triples": sum(v for k, v in edge_types.items() if k not in ("HAS_SECTION", "HAS_CLAUSE", "MENTIONS", "REFERS_TO")),
    }


def export_graph(G: nx.MultiDiGraph, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    nodes = [{"id": n, **{k: v for k, v in d.items()}} for n, d in G.nodes(data=True)]
    edges = [{"source": u, "target": v, **d} for u, v, d in G.edges(data=True)]
    (out / "graph.json").write_text(json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=1), "utf-8")
    with open(out / "triples.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["head", "head_type", "relation", "tail", "tail_type", "source_clause"])
        for u, v, d in G.edges(data=True):
            if d["rel"] in ("HAS_SECTION", "HAS_CLAUSE", "MENTIONS"):
                continue
            w.writerow([G.nodes[u]["label"], G.nodes[u]["type"], d["rel"], G.nodes[v]["label"], G.nodes[v]["type"],
                        d.get("clause", "")])
    try:  # GraphML for Gephi / Neo4j import
        H = nx.DiGraph()
        for n, d in G.nodes(data=True):
            H.add_node(n, **{k: str(v) for k, v in d.items()})
        for u, v, d in G.edges(data=True):
            H.add_edge(u, v, rel=d["rel"])
        nx.write_graphml(H, out / "graph.graphml")
    except Exception as e:  # pragma: no cover
        print(f"[kg] graphml export skipped: {e}")
