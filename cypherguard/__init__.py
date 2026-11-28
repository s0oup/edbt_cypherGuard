"""CypherGuard: training-free reliability layer for LLM text-to-Cypher.

    from cypherguard import CypherGuard, Neo4jAdapter
    db = Neo4jAdapter("bolt://localhost:7687", "neo4j", "<password>").connect()
    cg = CypherGuard({"model": "gpt-5.4-mini", "api_key": "...",
                      "schema_path": "data/schemas/nba.txt"}, db=db)
    print(cg.predict("How many players have played for the Chicago Bulls?"))
"""
from .neo4j_adapter import Neo4jAdapter
from .pipeline import CypherGuard

__all__ = ["CypherGuard", "Neo4jAdapter"]
