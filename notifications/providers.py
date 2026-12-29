"""Envio de SMS pelo gateway configurado no .env (SMS_GATEWAY_*)."""
import logging

import requests
from django.conf import settings

logger = logging.getLogger("notifications")


class SmsSendError(Exception):
    pass


class BaseSmsProvider:
    def send(self, to_phone: str, body: str) -> dict:
        """Deve retornar um dict com pelo menos {'success': bool, 'raw': str}.
        Deve levantar SmsSendError em caso de falha."""
        raise NotImplementedError


class LocalGatewayProvider(BaseSmsProvider):
    """Integração de integração com o gateway SMS moçambicano.

    Preencha SMS_GATEWAY_BASE_URL / SMS_GATEWAY_API_KEY no .env quando as
    credenciais chegarem, e ajuste o formato da requisição abaixo conforme
    a documentação do gateway escolhido (payload, autenticação, path).
    """

    name = "local_gateway"

    def send(self, to_phone: str, body: str) -> dict:
        if not settings.SMS_GATEWAY_BASE_URL or not settings.SMS_GATEWAY_API_KEY:
            raise SmsSendError(
                "SMS_GATEWAY_BASE_URL / SMS_GATEWAY_API_KEY não configurados. "
                "Preencha o .env com as credenciais do gateway antes de usar SMS_PROVIDER=local."
            )
        try:
            response = requests.post(
                f"{settings.SMS_GATEWAY_BASE_URL.rstrip('/')}/send",
                headers={"Authorization": f"Bearer {settings.SMS_GATEWAY_API_KEY}"},
                json={
                    "to": to_phone,
                    "text": body,
                    "sender_id": settings.SMS_GATEWAY_SENDER_ID,
                },
                timeout=10,
            )
            response.raise_for_status()
            return {"success": True, "raw": response.text}
        except requests.RequestException as exc:
            raise SmsSendError(str(exc)) from exc


def get_sms_provider() -> BaseSmsProvider:
    return LocalGatewayProvider()
