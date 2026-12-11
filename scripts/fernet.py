"""Fernet mínimo en Python puro: compatibilidad byte a byte con `cryptography`.

¿Por qué existe esto? El dashboard y el correo también se ejecutan **dentro de la
app Android** (Chaquopy, CPython dentro del APK). Allí se evita instalar
paquetes con código nativo (`cryptography` obliga a compilar ruedas por ABI y a
multiplicar el tamaño del APK), así que la parte del MCP oficial de COROS que
cifra el refresh token se quedaría sin librería. `fernet.py` es esa librería en Python puro: misma clave, mismo token,
mismos resultados.

Formato de un token Fernet (versión 0x80):

    base64url( 0x80 | timestamp(8, big-endian) | IV(16) | AES-128-CBC(pad) | HMAC-SHA256(32) )

La clave (base64url de 32 bytes) **ya es** la concatenación de la clave de firma
(primeros 16 bytes) y la de cifrado (últimos 16): no hay derivación tipo PBKDF2.
Un token se considera válido si la firma cuadra y si su timestamp no es futuro.

Decisiones de seguridad, para que no haya que adivinarlas leyendo el código:

* La firma se **verifica antes de descifrar** (como `cryptography`), así que un
  token manipulado no llega al descifrador.
* La comparación de firmas es en tiempo constante (`hmac.compare_digest`).
* TTL opcional, en segundos; sin TTL se acepta cualquier antigüedad.
* Los mensajes de error son genéricos (`InvalidToken`), sin filtrar si falló la
  firma, el relleno o el formato.

Esto **no** sustituye a `cryptography` en el servidor: `coros_token_store.py`
sigue usándola y solo cae aquí si no está instalada.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time
from typing import Optional

BLOCK_SIZE = 16
SECRETS_LEN = 32


class InvalidToken(Exception):
    """Token ilegible: firma mala, formato raro, caducado o relleno inválido."""


# ---------------------------------------------------------------------------
# AES-128 (solo cifrado/descifrado de un bloque, que es lo que hace CBC)
# ---------------------------------------------------------------------------

def _xtime(a: int) -> int:
    a <<= 1
    if a & 0x100:
        a ^= 0x11B
    return a & 0xFF


def _gmul(a: int, b: int) -> int:
    """Multiplicación en GF(2^8) con el polinomio del AES."""
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


def _build_sbox():
    """S-box del AES calculada (no 256 constantes a mano, más fácil de revisar)."""
    sbox = [0] * 256
    inverse = [0] * 256
    for i in range(256):
        # Inverso multiplicativo (0 se queda en 0) + transformación afín
        if i:
            for j in range(1, 256):
                if _gmul(i, j) == 1:
                    inverse[i] = j
                    break
        x = inverse[i]
        s = x
        for shift in range(1, 5):
            s ^= ((x << shift) | (x >> (8 - shift))) & 0xFF
        sbox[i] = s ^ 0x63
    inv_sbox = [0] * 256
    for i, v in enumerate(sbox):
        inv_sbox[v] = i
    return sbox, inv_sbox


SBOX, INV_SBOX = _build_sbox()


def _expand_key(key: bytes):
    """AES-128: 11 claves de ronda de 16 bytes desde una clave de 16."""
    if len(key) != 16:
        raise ValueError("AES-128 necesita una clave de 16 bytes")
    words = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        temp = list(words[i - 1])
        if i % 4 == 0:
            temp = temp[1:] + temp[:1]                    # RotWord
            temp = [SBOX[b] for b in temp]                # SubWord
            temp[0] ^= rcon
            rcon = _xtime(rcon)
        words.append([words[i - 4][j] ^ temp[j] for j in range(4)])
    return [sum(words[4 * r:4 * r + 4], []) for r in range(11)]


def _add_round_key(state, round_key):
    for i in range(16):
        state[i] ^= round_key[i]


def _shift_rows(state, inverse=False):
    def idx(r, c):
        return 4 * ((c + (3 * r if inverse else r)) % 4) + r
    return [state[idx(r, c)] for c in range(4) for r in range(4)]


def _mix_columns(state, inverse=False):
    m = ((14, 11, 13, 9), (9, 14, 11, 13), (13, 9, 14, 11), (11, 13, 9, 14)) if inverse else \
        ((2, 3, 1, 1), (1, 2, 3, 1), (1, 1, 2, 3), (3, 1, 1, 2))
    out = [0] * 16
    for c in range(4):
        col = state[4 * c:4 * c + 4]
        for r in range(4):
            out[4 * c + r] = (
                _gmul(col[0], m[r][0]) ^ _gmul(col[1], m[r][1]) ^
                _gmul(col[2], m[r][2]) ^ _gmul(col[3], m[r][3])
            )
    return out


def _encrypt_block(key_schedule, block: bytes) -> bytes:
    state = list(block)
    _add_round_key(state, key_schedule[0])
    for rnd in range(1, 10):
        state = [SBOX[b] for b in state]
        state = _shift_rows(state)
        state = _mix_columns(state)
        _add_round_key(state, key_schedule[rnd])
    state = [SBOX[b] for b in state]
    state = _shift_rows(state)
    _add_round_key(state, key_schedule[10])
    return bytes(state)


def _decrypt_block(key_schedule, block: bytes) -> bytes:
    state = list(block)
    _add_round_key(state, key_schedule[10])
    for rnd in range(9, 0, -1):
        state = _shift_rows(state, inverse=True)
        state = [INV_SBOX[b] for b in state]
        _add_round_key(state, key_schedule[rnd])
        state = _mix_columns(state, inverse=True)
    state = _shift_rows(state, inverse=True)
    state = [INV_SBOX[b] for b in state]
    _add_round_key(state, key_schedule[0])
    return bytes(state)


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def _cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """CBC con relleno PKCS7 (como el de `cryptography`)."""
    schedule = _expand_key(key)
    pad = BLOCK_SIZE - len(data) % BLOCK_SIZE
    data = data + bytes([pad]) * pad
    out, prev = [], iv
    for i in range(0, len(data), BLOCK_SIZE):
        prev = _encrypt_block(schedule, _xor(data[i:i + BLOCK_SIZE], prev))
        out.append(prev)
    return b"".join(out)


def _cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:  # noqa: D401
    if not data or len(data) % BLOCK_SIZE:
        raise InvalidToken()
    schedule = _expand_key(key)
    out, prev = [], iv
    for i in range(0, len(data), BLOCK_SIZE):
        block = data[i:i + BLOCK_SIZE]
        out.append(_xor(_decrypt_block(schedule, block), prev))
        prev = block
    plain = b"".join(out)
    pad = plain[-1]
    if pad < 1 or pad > BLOCK_SIZE or plain[-pad:] != bytes([pad]) * pad:
        raise InvalidToken()
    return plain[:-pad]


# ---------------------------------------------------------------------------
# API de Fernet
# ---------------------------------------------------------------------------

def _b64url_decode(data) -> bytes:
    if isinstance(data, str):
        data = data.encode("ascii")
    return base64.urlsafe_b64decode(data + b"=" * (-len(data) % 4))


def _b64url_encode(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data)


def _derive(raw_key: bytes):
    """(clave de firma, clave de cifrado) a partir de la clave Fernet.

    El formato es `base64url(signing_key ‖ encryption_key)`, 32 bytes en total.
    Ojo: no se aplica PBKDF2 (es un error fácil de cometer, porque hay
    implementaciones que sí lo hacen); así los tokens cuadran con los de
    `cryptography` y con los vectores oficiales de la especificación.
    """
    if isinstance(raw_key, str):
        raw_key = raw_key.encode("ascii")
    try:
        key = _b64url_decode(raw_key)
    except Exception as exc:  # noqa: BLE001 — igual que cryptography: clave inválida
        raise ValueError("La clave Fernet no es base64url válido") from exc
    if len(key) != SECRETS_LEN:
        raise ValueError("La clave Fernet debe tener 32 bytes")
    return key[:16], key[16:]


class Fernet:
    """Misma interfaz y mismo formato que `cryptography.fernet.Fernet`."""

    def __init__(self, key):
        self._signing_key, self._encryption_key = _derive(key)

    @staticmethod
    def generate_key() -> bytes:
        return _b64url_encode(os.urandom(SECRETS_LEN))

    def encrypt(self, data: bytes) -> bytes:
        return self.encrypt_at_time(data, int(time.time()))

    def encrypt_at_time(self, data: bytes, current_time: int) -> bytes:
        iv = os.urandom(BLOCK_SIZE)
        return self._encrypt_from_parts(data, current_time, iv)

    def _encrypt_from_parts(self, data: bytes, current_time: int, iv: bytes) -> bytes:
        ciphertext = _cbc_encrypt(self._encryption_key, iv, data)
        basic_parts = b"\x80" + struct.pack(">Q", current_time) + iv + ciphertext
        tag = hmac.new(self._signing_key, basic_parts, hashlib.sha256).digest()
        return _b64url_encode(basic_parts + tag)

    def _get_unverified_token_data(self, token):
        if isinstance(token, str):
            token = token.encode("ascii")
        try:
            data = _b64url_decode(token)
        except Exception as exc:  # noqa: BLE001
            raise InvalidToken() from exc
        if not data or data[0] != 0x80:
            raise InvalidToken()
        if len(data) < 1 + 8 + BLOCK_SIZE + 32:
            raise InvalidToken()
        return data

    def decrypt(self, token, ttl: Optional[int] = None) -> bytes:
        data = self._get_unverified_token_data(token)
        return self._decrypt_data(data, int(time.time()), ttl)

    def _decrypt_data(self, data: bytes, timestamp: int, ttl: Optional[int]) -> bytes:
        if ttl is not None:
            if not isinstance(ttl, int):
                raise TypeError("ttl debe ser un entero de segundos")
            # Caduca si el momento del token + ttl ya pasó.
            if struct.unpack(">Q", data[1:9])[0] + ttl < timestamp:
                raise InvalidToken()
        expected = hmac.new(self._signing_key, data[:-32], hashlib.sha256).digest()
        if not hmac.compare_digest(data[-32:], expected):
            raise InvalidToken()
        return _cbc_decrypt(self._encryption_key, data[9:9 + BLOCK_SIZE], data[25:-32])
