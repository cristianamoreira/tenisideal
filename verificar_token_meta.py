#!/usr/bin/env python3
"""Vigia mensal do token da Meta. Com token de Página de longa duração a
expiração não deve acontecer — este script é o alarme de incêndio caso a Meta
invalide o token (troca de senha, revisão de segurança etc.).

Checa via /debug_token e manda e-mail (Brevo) se inválido ou expirando em
menos de 10 dias. Fail-open: sai 0 sempre.
"""
import os
import sys
import json
import time
import datetime
import urllib.request

import meta_api

ALERTA_DIAS = 10


def avaliar_token(info):
    """info = campo 'data' do /debug_token. Retorna (ok, mensagem)."""
    if not info.get("is_valid"):
        return False, "Token INVÁLIDO — a publicação automática vai falhar."
    exp = info.get("expires_at") or 0
    if exp == 0:
        return True, "Token válido e não expira (token de Página de longa duração)."
    dias = (exp - time.time()) / 86400
    if dias < ALERTA_DIAS:
        return False, f"Token expira em {dias:.0f} dia(s) — renovar em SETUP_META_TOKENS.md."
    return True, f"Token válido, expira em {dias:.0f} dias."


def _alertar(msg):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    if not key or not email:
        return
    body = {"sender": {"email": os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br",
                       "name": "Vigia de token - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"🚨 Token da Meta precisa de atenção — {datetime.date.today().strftime('%d/%m')}",
            "htmlContent": f"<p>{msg}</p><p>Passo a passo de renovação: SETUP_META_TOKENS.md no repositório.</p>"}
    try:
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                     data=json.dumps(body).encode(),
                                     headers={"api-key": key, "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=30):
            print("alerta enviado")
    except Exception as e:
        print(f"[alerta não enviado] {e}", file=sys.stderr)


def main():
    token = os.environ.get("META_ACCESS_TOKEN", "")
    if not token:
        print("Sem META_ACCESS_TOKEN — vigia pulado (Fase 2 ainda não ligada).")
        sys.exit(0)
    try:
        d = meta_api._http(f"{meta_api.GRAPH}/debug_token",
                           {"input_token": token, "access_token": token}, metodo="GET")
        ok, msg = avaliar_token(d.get("data") or {})
        print(msg)
        if not ok:
            print(f"::warning::{msg}")
            _alertar(msg)
    except meta_api.MetaApiErro as e:
        print(f"::warning::debug_token falhou: {e}", file=sys.stderr)
        _alertar(f"Não consegui checar o token ({e}). Verifique manualmente.")
    sys.exit(0)


if __name__ == "__main__":
    main()
