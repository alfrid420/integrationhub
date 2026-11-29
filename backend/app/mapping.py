"""Payload mapping: source fields -> normalized internal schema.

A mapping is a list of field rules, configured per connector:
  {"source": "ticket.title", "target": "title", "required": true}
  {"source": "ticket.priority", "target": "priority", "default": "medium"}
  {"target": "source_system", "transform": "static", "value": "opsbridge"}
  {"source": "ticket.id", "target": "external_ref", "transform": "template",
   "template": "OPS-{value}"}
  {"source": "ticket.title", "target": "title_upper", "transform": "uppercase"}

Rule keys:
  - source: dot-path into the incoming payload (absent for static rules).
  - target: key in the normalized payload (dot-paths create nested dicts).
  - required: if true and the source value is missing/None -> mapping fails.
  - default: value used when the source is missing (only when not required).
  - transform: rename (default) | static | template | uppercase | lowercase.
  - value: for static rules. template: for template rules ({value} = source).

Missing a required field raises MappingError with a clear message naming
the field — the receiver returns 422 and records the event as failed.
"""
from typing import Any


class MappingError(ValueError):
    pass


def _get_path(payload: dict, path: str):
    """Dot-path lookup: 'ticket.title' -> payload['ticket']['title']."""
    current: Any = payload
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None, False
        current = current[part]
    return current, True


def _set_path(payload: dict, path: str, value: Any):
    """Dot-path assignment, creating nested dicts as needed."""
    parts = path.split(".")
    current = payload
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    current[parts[-1]] = value


def apply_mapping(raw_payload: dict, mapping: list) -> dict:
    """Map a raw payload to the normalized schema. Raises MappingError."""
    if not isinstance(raw_payload, dict):
        raise MappingError("Payload must be a JSON object")
    normalized: dict = {}
    for rule in mapping or []:
        target = rule.get("target")
        if not target:
            continue
        transform = rule.get("transform", "rename")
        if transform == "static":
            _set_path(normalized, target, rule.get("value"))
            continue
        source = rule.get("source")
        value, found = _get_path(raw_payload, source) if source else (None, False)
        if not found or value is None:
            if rule.get("required"):
                raise MappingError(f"Required field missing: '{source}'")
            if "default" in rule:
                _set_path(normalized, target, rule["default"])
            continue
        if transform == "template":
            template = rule.get("template", "{value}")
            _set_path(normalized, target, template.replace("{value}", str(value)))
        elif transform == "uppercase":
            _set_path(normalized, target, str(value).upper())
        elif transform == "lowercase":
            _set_path(normalized, target, str(value).lower())
        else:  # rename
            _set_path(normalized, target, value)
    return normalized


def validate_mapping_config(mapping: list) -> list[str]:
    """Check a mapping config for obvious mistakes. Returns error strings."""
    errors = []
    if not isinstance(mapping, list):
        return ["Mapping must be a list of field rules"]
    for i, rule in enumerate(mapping):
        if not isinstance(rule, dict):
            errors.append(f"Rule {i}: must be an object")
            continue
        if not rule.get("target"):
            errors.append(f"Rule {i}: missing 'target'")
        transform = rule.get("transform", "rename")
        if transform not in ("rename", "static", "template", "uppercase", "lowercase"):
            errors.append(f"Rule {i}: unknown transform '{transform}'")
        if transform == "static" and "value" not in rule:
            errors.append(f"Rule {i}: static transform needs a 'value'")
        if transform != "static" and not rule.get("source"):
            errors.append(f"Rule {i}: missing 'source'")
    return errors
