from __future__ import annotations

from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from src.storage.db import DATA_DIR


class SecretKeyError(Exception):
    pass


class DecryptionError(Exception):
    pass


class CredentialCipher:
    def __init__(self, key_path: Path | None = None) -> None:
        self.key_path = key_path or (DATA_DIR / "secret.key")
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.key_path.exists():
            key = Fernet.generate_key()
            self.key_path.write_bytes(key)
            return key

        key_data = self.key_path.read_bytes().strip()
        try:
            Fernet(key_data)
        except Exception as exc:
            raise SecretKeyError(
                f"Файл ключа поврежден: {self.key_path}. Невозможно расшифровать сохраненные ключи."
            ) from exc
        return key_data

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode("utf-8")).decode("utf-8")

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise DecryptionError("Не удалось расшифровать данные API. Сохраните ключи заново.") from exc
