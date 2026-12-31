"""Functionality for dynamic SPARQL query modifcation."""

import re
import threading
from itertools import chain
from typing import overload

from rdflib import Variable
from rdflib.plugins.sparql.parser import SelectClause, parseQuery
from rdflib.plugins.sparql.parserutils import CompValue, ParseResults

from rdfproxy.utils.exceptions import QueryConstructionException

_parse_query_lock: threading.Lock = threading.Lock()


def parse_query(query: str) -> CompValue:
    """Parse a SPARQL query with RDFLib's parseQuery while holding a process-wide lock.

    Note that parsing a string always invokes the same parse actions, so once a query has been
    parsed here, parsing the same query again without the lock (e.g. in `sparqlx`) is safe.
    """
    with _parse_query_lock:
        _, parse_object = parseQuery(query)

    return parse_object


def replace_query_select_clause(
    query: str, repl: str, *, subquery: bool = False
) -> str:
    """Replace the projection, keeping dataset clauses only in the outer query."""
    match = re.search(r"select\s+.*?(?=\s+where)", query, re.IGNORECASE | re.DOTALL)
    if match is None:
        raise QueryConstructionException("Unable to obtain SELECT clause.")

    start, end = match.span()
    if not subquery and re.search(r"\bfrom\b", query, re.IGNORECASE):
        # FROM can also appear in a projection expression or a comment. Use
        # RDFLib's SELECT grammar to find the boundary in the original text.
        with _parse_query_lock:
            clause = SelectClause.copy().parse_with_tabs()
            projection = next(clause.scan_string(query, max_matches=1), None)
        if projection is None:
            raise QueryConstructionException("Unable to obtain SELECT clause.")
        _, start, end = projection

    return query[:start] + repl + query[end:]


def remove_sparql_prefixes(query: str) -> str:
    """Remove SPARQL prefixes from a query.

    This is needed for subquery injection, because subqueries cannot have prefixes.
    Note that this is not generic, all prefixes are simply cut from the subquery
    and are not resolved against the outer query prefixes.
    """
    prefix_pattern = re.compile(r"PREFIX\s+\w*:\s?<[^>]+>\s*", flags=re.IGNORECASE)
    cleaned_query = re.sub(prefix_pattern, "", query).strip()
    return cleaned_query


def inject_into_query(
    query: str, injectant: str, inject_into_pattern: bool = True
) -> str:
    """Inject some injectant (e.g. subquery or filter clause) into a query.

    If inject_into_pattern is True, the injectant will be wrapped in its own graph pattern.
    """
    if (tail := re.search(r"}[^}]*\Z", query)) is None:
        raise QueryConstructionException(
            "Unable to inject subquery."
        )  # pragma: no cover

    _tail_index: int = tail.start()
    _injectant: str = f"{{{injectant}}}" if inject_into_pattern else injectant

    injected_query: str = f"{query[:_tail_index]} {_injectant} {query[_tail_index:]}"
    return injected_query


def add_solution_modifier(
    query: str,
    *,
    order_by: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> str:
    """Add optional solution modifiers in SPARQL-conformant order to a query."""
    modifiers = []

    if order_by is not None:
        modifiers.append(f"order by {order_by}")
    if limit is not None:
        modifiers.append(f"limit {limit}")
    if offset is not None:
        modifiers.append(f"offset {offset}")

    return f"{query} {' '.join(modifiers)}".strip()


@overload
def _compvalue_to_dict(comp_value: dict | CompValue) -> dict: ...


@overload
def _compvalue_to_dict(comp_value: list | ParseResults) -> list: ...


def _compvalue_to_dict(comp_value: CompValue):
    """Convert a CompValue parsing object into a Python dict/list representation.

    Helper for get_query_projection.
    """
    if isinstance(comp_value, dict):
        return {key: _compvalue_to_dict(value) for key, value in comp_value.items()}
    elif isinstance(comp_value, list | ParseResults):
        return [_compvalue_to_dict(item) for item in comp_value]
    else:
        return comp_value


def get_query_projection(query: str) -> list[Variable]:
    """Parse a SPARQL SELECT query and extract the ordered bindings projection.

    The first case handles explicit/literal binding projections.
    The second case handles implicit/* binding projections.
    The third case handles implicit/* binding projections with VALUES.
    """
    _parse_result: CompValue = parse_query(query=query)
    parsed_query: dict = _compvalue_to_dict(_parse_result)

    match parsed_query:
        case {"projection": projection}:
            return [i["var"] for i in projection]
        case {"where": {"part": [{"triples": triples}]}}:
            projection = dict.fromkeys(
                i for i in chain.from_iterable(triples) if isinstance(i, Variable)
            )
            return list(projection)
        case {"where": {"part": [{"var": var}]}}:
            return var
        case _:  # pragma: no cover
            raise Exception("Unable to obtain query projection.")
