class EngineError(Exception):
    """Base class for deterministic-engine errors surfaced to the API as 4xx."""


class MissingPatientInputError(EngineError):
    def __init__(self, field: str):
        self.field = field
        super().__init__(f"Missing required patient input: {field}")


class InvalidDoseConfigurationError(EngineError):
    """Raised when a RegimenDrug row's dose configuration cannot be computed (data bug, not user error)."""
