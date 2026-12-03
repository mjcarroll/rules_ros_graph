"""Check parameter overrides against their NoDL declarations."""

_SCALARS = {"bool": (bool,), "int": (int,), "double": (float,), "string": (str,)}
_VALIDATORS = {
    "bounds<>": lambda v, a: a[0] <= v <= a[1],
    "gt<>": lambda v, a: v > a[0],
    "gt_eq<>": lambda v, a: v >= a[0],
    "lt<>": lambda v, a: v < a[0],
    "lt_eq<>": lambda v, a: v <= a[0],
    "one_of<>": lambda v, a: v in a[0],
}


def _matches(value, type_name):
    if type_name.endswith("_array"):
        element = type_name[: -len("_array")]
        return isinstance(value, list) and all(_matches(v, element) for v in value)
    if type_name not in _SCALARS:
        raise ValueError(f"parameter type {type_name!r} is not supported yet")
    # bool is a subclass of int in Python, but not in ROS
    return type(value) in _SCALARS[type_name]


def effective_values(fqn, definitions, overrides):
    """Return each declared parameter's value at startup, raising on a bad override."""
    unknown = sorted(set(overrides) - set(definitions))
    if unknown:
        raise ValueError(f"{fqn}: overrides for undeclared parameters: {unknown}")
    values = {}
    for name, definition in definitions.items():
        value = overrides.get(name, definition.get("default_value"))
        if value is None:
            raise ValueError(f"{fqn}: parameter {name} has no default and no override")
        if not _matches(value, definition["type"]):
            raise ValueError(f"{fqn}: parameter {name} must be {definition['type']}, got {value!r}")
        for validator, arguments in (definition.get("validation") or {}).items():
            # Validators not listed here are left to the node to enforce at startup.
            if validator in _VALIDATORS and arguments is not None and not _VALIDATORS[validator](value, arguments):
                raise ValueError(f"{fqn}: parameter {name}={value!r} violates {validator} {arguments}")
        values[name] = value
    return values
