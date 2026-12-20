"""
Validação da assinatura dos webhooks do Debito Pay.

⚠️ SUPOSIÇÃO a confirmar na documentação do Debito Pay: assinatura
   HMAC-SHA256 em hexadecimal, calculada sobre o CORPO BRUTO do pedido
   com o DEBITOPAY_WEBHOOK_SECRET, enviada num header (nome configurável
   em DEBITOPAY_SIGNATURE_HEADER). Aceitamos "<hex>" ou "sha256=<hex>".
   Se o provedor enviar também um timestamp, o texto assinado passa a ser
   "<timestamp>.<corpo>" e rejeitamos pedidos fora da tolerância (anti-replay).
"""
import hashlib
import hmac
import time


def compute_signature(secret: str, raw_body: bytes, timestamp: str = "") -> str:
    signed = (timestamp.encode() + b"." + raw_body) if timestamp else raw_body
    return hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def verify_signature(secret: str, raw_body: bytes, header_value: str,
                     timestamp: str = "", tolerance_seconds: int = 300) -> bool:
    # Sem segredo configurado NUNCA aceitamos (evita webhook "aberto").
    if not secret or not header_value:
        return False

    if timestamp:
        try:
            if abs(time.time() - float(timestamp)) > tolerance_seconds:
                return False  # fora da janela: possível replay
        except ValueError:
            return False

    received = header_value.strip()
    if received.lower().startswith("sha256="):
        received = received[7:]

    expected = compute_signature(secret, raw_body, timestamp)
    # compare_digest evita ataques de temporização
    return hmac.compare_digest(expected.lower(), received.lower())
