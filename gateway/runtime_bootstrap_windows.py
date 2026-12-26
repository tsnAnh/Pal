class RefusedOwner(PermissionError):
    """This user's gateway, behind a boundary this client must not cross. ``str()`` is the remedy
    (the refused-owner wording above); ``reason_code`` is the bounded code discovery reports."""

    def __init__(self, reason_code: str, pid: int, remedy: str):
        super().__init__(remedy)
        self.reason_code, self.pid = reason_code, pid
