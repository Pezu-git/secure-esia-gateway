"""Проверка TLS и настройка доверия к центру демонстрационного стенда"""

from pathlib import Path
import sys

from PySide6.QtCore import QByteArray
from PySide6.QtNetwork import (
    QSsl,
    QSslCertificate,
    QSslConfiguration,
    QSslSocket,
)


if getattr(sys, "frozen", False):
    # В собранном приложении настройки лежат рядом с .exe.
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    # При запуске из исходников поднимаемся из client/ в корень проекта.
    PROJECT_ROOT = Path(__file__).resolve().parent.parent

CA_CERTIFICATE_PATH = (
    PROJECT_ROOT / "runtime" / "certs" / "gateway-ca.crt"
)


def configure_tls() -> None:
    """Настраивает TLS до создания сетевых менеджеров приложения."""
    if not QSslSocket.supportsSsl():
        raise RuntimeError(
            "В текущем окружении PySide6 недоступна поддержка TLS."
        )

    try:
        certificate_data = CA_CERTIFICATE_PATH.read_bytes()
    except OSError:
        raise RuntimeError(
            "Не удалось прочитать сертификат центра. "
            f"Проверьте наличие файла: {CA_CERTIFICATE_PATH}"
        ) from None

    certificates = QSslCertificate.fromData(
        QByteArray(certificate_data),
        QSsl.EncodingFormat.Pem,
    )

    if len(certificates) != 1 or certificates[0].isNull():
        raise ValueError(
            "gateway-ca.crt должен содержать один сертификат "
            "центра в формате PEM."
        )

    configuration = QSslConfiguration.defaultConfiguration()

    # Для этого стенда доверие явно переданному центру
    configuration.setCaCertificates(certificates)

    # Проверка сертификата сервера остаётся обязательной
    configuration.setPeerVerifyMode(
        QSslSocket.PeerVerifyMode.VerifyPeer
    )
    configuration.setProtocol(
        QSsl.SslProtocol.TlsV1_2OrLater
    )

    QSslConfiguration.setDefaultConfiguration(configuration)