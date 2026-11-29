"""Payload mapping unit tests."""
import pytest

from app.mapping import MappingError, apply_mapping, validate_mapping_config

MAPPING = [
    {"source": "ticket.id", "target": "external_ref", "transform": "template", "template": "OPS-{value}"},
    {"source": "ticket.title", "target": "title", "required": True},
    {"source": "ticket.priority", "target": "priority", "default": "medium"},
    {"source": "ticket.category", "target": "category"},
    {"target": "source_system", "transform": "static", "value": "opsbridge"},
    {"source": "ticket.title", "target": "title_upper", "transform": "uppercase"},
    {"source": "ticket.customer.name", "target": "customer.name"},
]

PAYLOAD = {
    "ticket": {
        "id": 101, "title": "Invoice wrong", "priority": "high",
        "customer": {"name": "Priya Sharma"},
    }
}


def test_rename_and_template():
    out = apply_mapping(PAYLOAD, MAPPING)
    assert out["external_ref"] == "OPS-101"
    assert out["title"] == "Invoice wrong"
    assert out["source_system"] == "opsbridge"


def test_default_used_when_missing():
    out = apply_mapping(PAYLOAD, MAPPING)
    assert out["priority"] == "high"  # present in payload
    payload2 = {"ticket": {"id": 5, "title": "x"}}
    out2 = apply_mapping(payload2, MAPPING)
    assert out2["priority"] == "medium"


def test_missing_required_field_raises():
    with pytest.raises(MappingError, match="ticket.title"):
        apply_mapping({"ticket": {"id": 1}}, MAPPING)


def test_optional_missing_field_skipped():
    out = apply_mapping({"ticket": {"id": 1, "title": "x"}}, MAPPING)
    assert "category" not in out


def test_uppercase_and_nested_target():
    out = apply_mapping(PAYLOAD, MAPPING)
    assert out["title_upper"] == "INVOICE WRONG"
    assert out["customer"]["name"] == "Priya Sharma"


def test_lowercase_transform():
    out = apply_mapping(PAYLOAD, [{"source": "ticket.title", "target": "t", "transform": "lowercase"}])
    assert out["t"] == "invoice wrong"


def test_non_dict_payload_raises():
    with pytest.raises(MappingError):
        apply_mapping(["not", "a", "dict"], MAPPING)


def test_empty_mapping_returns_empty():
    assert apply_mapping(PAYLOAD, []) == {}


def test_validate_mapping_config_ok():
    assert validate_mapping_config(MAPPING) == []


def test_validate_mapping_config_errors():
    errors = validate_mapping_config([
        {"source": "a"},  # no target
        {"source": "a", "target": "b", "transform": "teleport"},  # bad transform
        {"target": "c", "transform": "static"},  # static without value
        {"target": "d", "transform": "rename"},  # no source
    ])
    assert len(errors) == 4
