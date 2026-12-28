from enum import StrEnum


class NodeKind(StrEnum):
    REPOSITORY = "repository"
    PROVIDER = "provider"
    ENDPOINT = "endpoint"
    FIELD = "field"
    PACKAGE = "package"
    MODULE = "module"
    FUNCTION = "function"
    CHANGE = "change"
    REPAIR = "repair"
    TEST = "test"
    INCIDENT = "incident"


class EdgeKind(StrEnum):
    USES = "uses"
    CONTAINS = "contains"
    CALLS = "calls"
    DEPENDS_ON = "depends_on"
    AFFECTS = "affects"
    RESOLVES = "resolves"
    VALIDATES = "validates"
