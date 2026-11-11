"""хеширование и проверка паролей."""

from pwdlib import PasswordHash


password_hasher = PasswordHash.recommended()