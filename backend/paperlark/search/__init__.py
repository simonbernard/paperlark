"""Search: one query box, interpreted into a typed plan and executed without the model writing SQL.

A query becomes a `SearchPlan`: hard filters over the library's features, words
and exact phrases for full-text search, and a phrase for semantic search. Rules
read explicit syntax; the text model interprets natural language (`planner`).
The executor turns only this plan into parameterized SQL (`execute`); the
response returns the plan so the user sees and corrects the interpretation.
"""
