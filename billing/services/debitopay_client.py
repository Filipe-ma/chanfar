"""
Cliente HTTP do Debito Pay (Payments API).

Segue a documentação oficial da Debito Pay Payments API:
  POST /payment-orchestrator            (action=process | check-status)
  POST /payment-orchestrator?action=payout   (B2C M-Pesa)
  GET  /wallet-balance

As credenciais vêm SEMPRE de settings.DEBITOPAY (que lê o .env) —
nunca escreva chaves no código.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger("billing")


class DebitoPayError(Exception):
    """Erro ao falar com o Debito Pay (rede, timeout ou resposta de erro)."""

    def __init__(self, message, status_code=None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class DebitoPayClient:
    def __init__(self):
        cfg = settings.DEBITOPAY
        self.base_url = cfg["BASE_URL"].rstrip("/")
        self.api_key = cfg["API_KEY"]
        self.timeout = cfg["TIMEOUT"]

    def _headers(self, customer_ctx=None, idempotency_key=None):
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # Contexto do cliente final (antifraude do provedor)
        if customer_ctx:
            headers["X-Customer-IP"] = customer_ctx.get("ip") or ""
            headers["X-Customer-User-Agent"] = customer_ctx.get("user_agent") or ""
            headers["X-Customer-Origin"] = customer_ctx.get("origin") or ""
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key
        return headers

    def _request(self, method, path, **kwargs):
        if not self.api_key:
            raise DebitoPayError("DEBITOPAY_API_KEY não configurada.")
        try:
            response = requests.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise DebitoPayError(f"Falha de comunicação com o Debito Pay: {exc.__class__.__name__}") from exc

        try:
            data = response.json()
        except ValueError:
            data = {"raw": response.text[:500]}

        if response.status_code >= 400:
            # Nunca registamos o header Authorization — só status e corpo.
            logger.warning("DebitoPay %s %s -> %s", method, path, response.status_code)
            raise DebitoPayError(
                f"Debito Pay respondeu {response.status_code}", status_code=response.status_code, body=data
            )
        return data

    def post(self, path, payload, idempotency_key=None, customer_ctx=None):
        return self._request(
            "POST", path, json=payload, headers=self._headers(customer_ctx, idempotency_key)
        )

    def get(self, path, params=None):
        return self._request("GET", path, params=params, headers=self._headers())

    def check_status(self, payment_id):
        """Consulta o estado de um pagamento (documentação: action="check-status").
        Útil para reconciliação quando o webhook se perde. Devolve o dict "payment"."""
        data = self.post("/payment-orchestrator", {"action": "check-status", "payment_id": str(payment_id)})
        return data.get("payment") or {}

    def payout_mpesa(self, payload):
        """B2C M-Pesa (documentação: POST /payment-orchestrator?action=payout)."""
        return self.post("/payment-orchestrator?action=payout", payload)
