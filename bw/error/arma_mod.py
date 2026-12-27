from collections.abc import Iterator

from bw.error.base import BwServerError, ClientError
from bw.server_ops.arma.types import WorkshopId


class ArmaModError(BwServerError):
    def __init__(self, reason: str, status: int = 500):
        super().__init__(f'An error occured with a mod: {reason}', status=status)


class ModNotDefined(ArmaModError):
    def __init__(self, mod_name: str, status: int = 500):
        super().__init__(f'Mod "{mod_name}" is not defined in the configuration.', status)


class ModAlreadyDefined(ArmaModError):
    def __init__(self, mod_name: str, status: int = 500):
        super().__init__(f'Mod "{mod_name}" is already defined.', status)


class ModMissingField(ArmaModError):
    def __init__(self, mod_name: str, field_name: str, status: int = 500):
        super().__init__(f'Mod "{mod_name}" is missing required field "{field_name}".', status)


class ModFieldInvalid(ArmaModError):
    def __init__(self, mod_name: str, field_name: str, reason: str | None = None, status: int = 500):
        if reason:
            super().__init__(f'Mod "{mod_name}" has invalid field "{field_name}": {reason}.', status)
        else:
            super().__init__(f'Mod "{mod_name}" is has invalid field field "{field_name}".', status)


class ModInvalidKind(ArmaModError):
    def __init__(self, mod_name: str, kind: str, valid_kinds: list[str], status: int = 500):
        super().__init__(f'Mod "{mod_name}" has invalid kind "{kind}". Must be one of {", ".join(valid_kinds)}.', status)


class DuplicateModWorkshopID(ArmaModError):
    def __init__(self, workshop_id: WorkshopId, this_mod_name: str, original_mod_name: str, status: int = 500):
        super().__init__(
            f'Mod "{this_mod_name}" has a workshop ID already defined by "{original_mod_name}" ({workshop_id}).', status
        )


class DuplicateModPath(ArmaModError):
    def __init__(self, mod_name: str, existing_mod: str, mod_path: str, status: int = 500):
        super().__init__(f'"{mod_name}" has a path already defined by "{existing_mod}": {mod_path}.', status)


class ModStoreError(ClientError):
    def __init__(self, reason: str):
        super().__init__(f'Database operation failed: {reason}')


class ModAlreadyExists(ModStoreError):
    def status(self):
        return 409

    def __init__(self, workshop_id: WorkshopId):
        super().__init__(f'Mod with workshop ID {workshop_id} already exists in the database.')


class ModCreationFailed(ModStoreError):
    def __init__(self, workshop_id: WorkshopId):
        super().__init__(f'Failed to create mod record for workshop ID {workshop_id}.')


class ModNotFound(ModStoreError):
    def status(self):
        return 404

    def __init__(self, workshop_id: WorkshopId):
        super().__init__(f'Mod with workshop ID {workshop_id} not found in the database.')


class ModFileValidationError(ArmaModError):
    def __init__(self, reason: str):
        super().__init__(reason, status=409)


class ModHasDll(ModFileValidationError):
    def __init__(self, name: str, found_dlls: Iterator[str]):
        super().__init__(f'"{name}" contains DLLs that are not whitelisted: {", ".join(found_dlls)}')


class ModFileHashMismatch(ModFileValidationError):
    def __init__(self, name: str, violations: list[str]):
        super().__init__(f'"{name}" failed file hash verification: {", ".join(violations)}')
