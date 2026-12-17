"""Excepciones de la librería."""
from __future__ import annotations


class CongaError(Exception):
    """Error genérico."""


class CongaConnectionError(CongaError):
    """No hay conexión con la nube o se ha cortado."""


class CongaAuthError(CongaError):
    """Usuario, contraseña o token rechazados."""


class CongaApiError(CongaError):
    """El servidor respondió con ``code != 0``."""

    def __init__(self, service: str, code: int, message: str = "") -> None:
        super().__init__(f"{service}: code={code} {message}".strip())
        self.service = service
        self.code = code


class CongaTimeoutError(CongaError):
    """El servidor o el robot no contestaron a tiempo."""


class CongaRobotError(CongaError):
    """El robot respondió a un comando con ``result != 0``."""

    def __init__(self, control: str, result: object) -> None:
        super().__init__(f"el robot rechazó {control}: result={result}")
        self.control = control
        self.result = result
