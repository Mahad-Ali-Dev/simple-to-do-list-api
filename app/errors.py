"""Domain errors that inner layers may raise."""


class NotFoundError(Exception):
    """The thing asked for does not exist."""

    def __init__(self, message: str = "task was not found", field: str = "id") -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class RuleError(Exception):
    """A business rule was broken; carries the name of the field at fault."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message
