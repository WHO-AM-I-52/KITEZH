"""Read-only клиент API Инвестиционной карты РФ."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import logging
import os
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


API_URL = (
    'https://investmapapi.economy.gov.ru/'
    'investrussia/map/v1/investmentplatform/getfullinfo'
)
DEFAULT_TIMEOUT_SECONDS = 20
DEFAULT_RETRY_DELAYS_SECONDS = (1.0, 3.0, 8.0)
_RETRYABLE_HTTP_CODES = {500, 502, 503, 504}

# Временный обход просроченного сертификата сервера: отпечатки SHA-256
# принимаемых сертификатов через запятую. Если переменная пуста, проверка
# сертификата работает как обычно. Обход действует только при ошибке
# "certificate has expired" и только для сертификата с совпавшим отпечатком.
PINNED_SHA256_ENV = 'INVESTMAP_RF_PINNED_SHA256'
_X509_V_ERR_CERT_HAS_EXPIRED = 10

logger = logging.getLogger(__name__)


class InvestmapRfClientError(RuntimeError):
    """Базовая ошибка read-only клиента Инвестиционной карты РФ."""


class InvestmapRfRateLimitedError(InvestmapRfClientError):
    """Внешний API ограничил частоту запросов."""


class InvestmapRfAccessError(InvestmapRfClientError):
    """Внешний API запретил доступ к карточке."""


class InvestmapRfNotFoundError(InvestmapRfClientError):
    """Внешний API не нашёл карточку."""


@dataclass(frozen=True)
class InvestmapRfCard:
    """Проверенный ответ API по одной инвестиционной площадке."""

    global_id: int
    filling_level: int | None
    region_code: int | None
    regions: list[str]
    payload: dict[str, Any]


def _build_url(global_id: int) -> str:
    try:
        normalized_id = int(global_id)
    except (TypeError, ValueError) as exc:
        raise ValueError('global_id должен быть целым числом.') from exc

    if normalized_id <= 0:
        raise ValueError('global_id должен быть положительным числом.')

    return f'{API_URL}?investmentPlatformId={normalized_id}'


def _parse_payload(raw_body: bytes, global_id: int) -> InvestmapRfCard:
    try:
        payload = json.loads(raw_body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvestmapRfClientError(
            'Внешний API вернул некорректный JSON.'
        ) from exc

    if not isinstance(payload, dict):
        raise InvestmapRfClientError(
            'Внешний API вернул неожиданный формат карточки.'
        )

    response_id = payload.get('id')
    try:
        response_id = int(response_id)
    except (TypeError, ValueError) as exc:
        raise InvestmapRfClientError(
            'Внешний API не вернул корректный идентификатор карточки.'
        ) from exc

    if response_id != global_id:
        raise InvestmapRfClientError(
            'Внешний API вернул карточку с другим идентификатором.'
        )

    filling_level = payload.get('fillingLevel')
    if filling_level is not None:
        try:
            filling_level = int(filling_level)
        except (TypeError, ValueError) as exc:
            raise InvestmapRfClientError(
                'Внешний API вернул некорректный fillingLevel.'
            ) from exc

    region_code = payload.get('regionCode')
    if region_code is not None:
        try:
            region_code = int(region_code)
        except (TypeError, ValueError) as exc:
            raise InvestmapRfClientError(
                'Внешний API вернул некорректный код региона.'
            ) from exc

    regions = payload.get('regions', [])
    if not isinstance(regions, list):
        regions = []

    return InvestmapRfCard(
        global_id=response_id,
        filling_level=filling_level,
        region_code=region_code,
        regions=[str(item) for item in regions],
        payload=payload,
    )


def _error_details(
    exc: urllib.error.HTTPError,
    raw_body: bytes,
) -> str:
    body = raw_body.decode('utf-8', errors='replace').strip()
    request_id = (
        exc.headers.get('X-Request-ID')
        or exc.headers.get('Request-ID')
        or exc.headers.get('Trace-ID')
    )

    details: list[str] = []
    if request_id:
        details.append(f'request_id={request_id}')
    if body:
        details.append(f'ответ={body!r}')

    return f' ({", ".join(details)})' if details else ''


def _pinned_fingerprints() -> frozenset[str]:
    """Читает закреплённые SHA-256 отпечатки из переменной окружения."""
    raw = os.environ.get(PINNED_SHA256_ENV, '')
    fingerprints = set()

    for item in raw.replace(';', ',').split(','):
        value = item.strip().lower().replace(':', '')
        if len(value) == 64 and all(ch in '0123456789abcdef' for ch in value):
            fingerprints.add(value)

    return frozenset(fingerprints)


def _certificate_error(exc: urllib.error.URLError) -> ssl.SSLCertVerificationError | None:
    reason = getattr(exc, 'reason', None)
    if isinstance(reason, ssl.SSLCertVerificationError):
        return reason
    return None


def _make_pinned_request(
    request: urllib.request.Request,
    *,
    timeout_seconds: int,
    fingerprints: frozenset[str],
) -> tuple[int, bytes]:
    """Выполняет запрос к серверу с просроченным, но закреплённым сертификатом."""
    parsed = urllib.parse.urlsplit(request.full_url)
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    connection = http.client.HTTPSConnection(
        parsed.hostname,
        parsed.port or 443,
        timeout=timeout_seconds,
        context=context,
    )

    try:
        connection.connect()
        der_certificate = connection.sock.getpeercert(binary_form=True)
        fingerprint = hashlib.sha256(der_certificate or b'').hexdigest()

        if fingerprint not in fingerprints:
            raise InvestmapRfClientError(
                'Сертификат сервера API просрочен, а его отпечаток '
                f'({fingerprint}) не совпадает с закреплённым в '
                f'{PINNED_SHA256_ENV}.'
            )

        logger.warning(
            'API Инвестиционной карты РФ: используется закреплённый '
            'просроченный сертификат %s.',
            fingerprint,
        )

        path = parsed.path or '/'
        if parsed.query:
            path = f'{path}?{parsed.query}'

        connection.request('GET', path, headers=dict(request.header_items()))
        response = connection.getresponse()
        body = response.read()

        if response.status >= 400:
            raise urllib.error.HTTPError(
                request.full_url,
                response.status,
                response.reason,
                response.msg,
                io.BytesIO(body),
            )

        return response.status, body
    except urllib.error.HTTPError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise urllib.error.URLError(exc) from exc
    finally:
        connection.close()

def _make_request(
    request: urllib.request.Request,
    *,
    timeout_seconds: int,
) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(
            request,
            timeout=timeout_seconds,
        ) as response:
            return response.status, response.read()
    except urllib.error.URLError as exc:
        if isinstance(exc, urllib.error.HTTPError):
            raise

        cert_error = _certificate_error(exc)
        if cert_error is None:
            raise

        # Ошибка сертификата не временная: повторять запрос бессмысленно.
        fingerprints = _pinned_fingerprints()
        expired = (
            getattr(cert_error, 'verify_code', None)
            == _X509_V_ERR_CERT_HAS_EXPIRED
        )

        if expired and fingerprints:
            return _make_pinned_request(
                request,
                timeout_seconds=timeout_seconds,
                fingerprints=fingerprints,
            )

        hint = (
            f' Для временного обхода укажите отпечаток в {PINNED_SHA256_ENV}.'
            if expired
            else ''
        )
        raise InvestmapRfClientError(
            'Сертификат сервера API Инвестиционной карты РФ не прошёл '
            f'проверку: {cert_error}.{hint}'
        ) from exc


def fetch_card(
    global_id: int,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    retry_delays_seconds: tuple[float, ...] = DEFAULT_RETRY_DELAYS_SECONDS,
) -> InvestmapRfCard:
    """Получает одну карточку с повторами временных ошибок API."""
    url = _build_url(global_id)
    normalized_id = int(global_id)
    request = urllib.request.Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': 'KITEZH/1.0 read-only monitor',
        },
        method='GET',
    )

    attempts_count = len(retry_delays_seconds) + 1

    for attempt_number in range(attempts_count):
        try:
            status_code, raw_body = _make_request(
                request,
                timeout_seconds=timeout_seconds,
            )
        except urllib.error.HTTPError as exc:
            error_body = exc.read()[:2000]
            error_text = error_body.decode(
                'utf-8',
                errors='replace',
            ).strip().lower()

            if exc.code == 404 or error_text == 'default backend - 404':
                raise InvestmapRfNotFoundError(
                    'Внешний API не нашёл карточку.'
                ) from exc

            if exc.code == 429:
                raise InvestmapRfRateLimitedError(
                    'Инвестиционная карта РФ ограничила частоту запросов.'
                ) from exc

            if exc.code in {401, 403}:
                raise InvestmapRfAccessError(
                    'Внешний API запретил доступ к карточке.'
                ) from exc

            can_retry = (
                exc.code in _RETRYABLE_HTTP_CODES
                and attempt_number < len(retry_delays_seconds)
            )
            if can_retry:
                time.sleep(retry_delays_seconds[attempt_number])
                continue

            raise InvestmapRfClientError(
                f'Внешний API вернул HTTP {exc.code} '
                f'после {attempt_number + 1} попыток.'
                f'{_error_details(exc, error_body)}'
            ) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            if attempt_number < len(retry_delays_seconds):
                time.sleep(retry_delays_seconds[attempt_number])
                continue

            raise InvestmapRfClientError(
                'Не удалось подключиться к API Инвестиционной карты РФ '
                f'после {attempt_number + 1} попыток: {exc}'
            ) from exc

        if status_code != 200:
            raise InvestmapRfClientError(
                f'Внешний API вернул HTTP {status_code}.'
            )

        return _parse_payload(raw_body, normalized_id)

    raise AssertionError('Непредвиденное завершение цикла повторных попыток.')
