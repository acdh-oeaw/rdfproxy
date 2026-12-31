"""Pagination must count the same dataset as the items query."""

import pytest
from pydantic import BaseModel
from rdflib import Dataset, Literal, URIRef

from rdfproxy import ConfigDict, SPARQLModelAdapter


class Item(BaseModel):
    subject: str
    label: str


class GroupedItem(BaseModel):
    model_config = ConfigDict(group_by="subject")

    subject: str
    label: list[str]


@pytest.mark.parametrize("model", [Item, GroupedItem])
@pytest.mark.parametrize(
    ("dataset_clause", "expected"),
    [("FROM NAMED <urn:other>", 0), ("FROM <urn:other>", 2)],
)
def test_page_counts_use_the_selected_dataset(model, dataset_clause, expected):
    dataset = Dataset()
    predicate = URIRef("urn:label")
    dataset.default_graph.add((URIRef("urn:a"), predicate, Literal("A")))
    other = dataset.graph(URIRef("urn:other"))
    other.add((URIRef("urn:b"), predicate, Literal("B")))
    other.add((URIRef("urn:c"), predicate, Literal("C")))

    query = f"SELECT ?subject ?label {dataset_clause} WHERE {{ ?subject <urn:label> ?label }}"
    page = SPARQLModelAdapter(target=dataset, query=query, model=model).get_page()

    assert len(page.items) == page.total == expected
    assert page.pages == (1 if expected else 0)
