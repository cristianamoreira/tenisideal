#!/usr/bin/env python3
"""Renovador quinzenal do token do Instagram (API com login do Instagram).

O token de longa duração vale 60 dias. Rodando nos dias 1 e 15 de cada mês,
cada renovação devolve mais 60 dias, então o token nunca chega a vencer.

- Token renovado igual ao atual: nada a salvar.
- Token renovado diferente: grava no secret META_ACCESS_TOKEN via `gh secret
  set` (precisa do secret GH_PAT_SECRETS: token do GitHub com permissão de
  escrita em Secrets). Sem ele, manda e-mail pedindo a atualização manual.
- Falha na renovação ou validade curta: e-mail de alerta (Brevo).

Fail-open: sai 0 sempre. Nunca imprime o token.
"""
import os
import sys
import json
import datetime
import subprocess
import urllib.request

import meta_api

ALERTA_DIAS = 10


def avaliar_validade(expires_in):
    """Retorna (ok, mensagem) a partir do expires_in (segundos)."""
    dias = expires_in / 86400
    if expires_in <= 0:
        return False, "A renovação não informou a validade do token — confira manualmente."
    if dias < ALERTA_DIAS:
        return False, f"Token renovado, mas expira em {dias:.0f} dia(s). Refaça o login (SETUP_META_TOKENS.md)."
    return True, f"Token renovado, válido por mais {dias:.0f} dias."


def _salvar_secret(novo_token):
    """Grava o novo token no secret do repositório. Retorna True se salvou."""
    pat = os.environ.get("GH_PAT_SECRETS", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not pat or not repo:
        return False
    try:
        r = subprocess.run(["gh", "secret", "set", "META_ACCESS_TOKEN", "-R", repo],
                           input=novo_token, text=True, capture_output=True,
                           env=dict(os.environ, GH_TOKEN=pat), timeout=60)
        if r.returncode != 0:
            print(f"[gh secret set falhou] {r.stderr[-300:]}", file=sys.stderr)
            return False
        return True
    except Exception as e:
        print(f"[gh secret set falhou] {e}", file=sys.stderr)
        return False


def _alertar(msg):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    if not key or not email:
        return
    body = {"sender": {"email": os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br",
                       "name": "Vigia de token - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"🚨 Token do Instagram precisa de atenção — {datetime.date.today().strftime('%d/%m')}",
            "htmlContent": f"<p>{msg}</p><p>Passo a passo: SETUP_META_TOKENS.md no repositório. "
                           "Enquanto isso, a publicação automática fica simulada e o e-mail diário continua.</p>"}
    try:
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                     data=json.dumps(body).encode(),
                                     headers={"api-key": key, "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=30):
            print("alerta enviado")
    except Exception as e:
        print(f"[alerta não enviado] {e}", file=sys.stderr)


def processar(token):
    """Renova e salva. Retorna (ok, mensagem). Não lança exceção.

    Token de usuário do sistema (EAA..., login unificado) não expira e não
    tem renovação: só confere se continua válido.
    """
    if meta_api.token_de_sistema(token):
        try:
            meta_api.validar_token_sistema(token)
            return True, "Token de usuário do sistema (não expira): válido, nada a renovar."
        except Exception as e:
            return False, (f"O token do Instagram parou de funcionar ({e}). Provável "
                           "revogação no app ou no portfólio. Gere um token novo no app "
                           "Tenis Ideal Publisher e atualize o secret META_ACCESS_TOKEN.")
    try:
        novo, expires_in = meta_api.renovar_token(token)
    except Exception as e:
        return False, (f"A renovação do token falhou ({e}). Se o login foi feito há menos "
                       "de 24h, ignore; senão, refaça o login do Instagram.")
    if novo != token:
        print(f"::add-mask::{novo}", flush=True)
        if not _salvar_secret(novo):
            return False, ("O Instagram devolveu um token NOVO e não consegui salvá-lo "
                           "(falta o secret GH_PAT_SECRETS ou ele expirou). Atualize o "
                           "secret META_ACCESS_TOKEN refazendo os passos 2 e 5 do SETUP_META_TOKENS.md. URGENTE: o token antigo pode parar de funcionar a qualquer momento.")
        print("Token novo salvo no secret META_ACCESS_TOKEN.")
    return avaliar_validade(expires_in)


def main():
    token = os.environ.get("META_ACCESS_TOKEN", "")
    if not token:
        print("Sem META_ACCESS_TOKEN — renovação pulada (publicação ainda não ligada).")
        sys.exit(0)
    ok, msg = processar(token)
    print(msg)
    if not ok:
        print(f"::warning::{msg}")
        _alertar(msg)
    sys.exit(0)


if __name__ == "__main__":
    main()
