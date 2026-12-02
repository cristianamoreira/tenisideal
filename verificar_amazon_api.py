#!/usr/bin/env python3
"""Verifica se a conta já tem acesso à PA API via Creators API da Amazon.

Critério da Amazon: 10 vendas qualificadas nos últimos 30 dias (janela móvel).
Este robô roda 1x por semana: faz uma chamada GetItems de teste com 2 ASINs do catálogo.
- Elegível  -> e-mail 🎉 avisando que liberou (aí ativamos o atualizador de preços Amazon)
- 403 AssociateNotEligible -> silêncio (só log); tenta de novo na semana seguinte
- Qualquer outro erro (credencial, token) -> e-mail ⚠️ pedindo atenção

Env: AMAZON_CREATORS_CLIENT_ID, AMAZON_CREATORS_CLIENT_SECRET
Opcionais (e-mail): BREVO_API_KEY, EMAIL_CUPONS, EMAIL_REMETENTE
Docs: https://affiliate-program.amazon.com/creatorsapi/docs/en-us/get-started/using-curl
"""
import os
import re
import ssl
import json
import datetime
import urllib.request
import urllib.error

PARTNER_TAG = "tenisideal26-20"
MARKETPLACE = "www.amazon.com.br"
TOKEN_URL = "https://api.amazon.com/auth/o2/token"
GETITEMS_URL = "https://creatorsapi.amazon/catalog/v1/getItems"

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


def asins_do_catalogo(n=2):
    """Extrai alguns ASINs dos links Amazon do site (frontend/shoes_data.js)."""
    c = open("frontend/shoes_data.js", encoding="utf-8").read()
    asins = re.findall(r"/dp/([A-Z0-9]{10})", c)
    vistos = []
    for a in asins:
        if a not in vistos:
            vistos.append(a)
        if len(vistos) >= n:
            break
    return vistos or ["B0CP4QJYM1"]  # fallback: um ASIN qualquer de tênis


def post_json(url, corpo, headers):
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json", **headers},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as r:
            return r.status, json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        try:
            corpo_erro = json.loads(e.read().decode("utf-8", "ignore"))
        except Exception:
            corpo_erro = {}
        return e.code, corpo_erro


def enviar_email(assunto, html):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    remet = os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br"
    if not key or not email:
        print("Sem secrets de e-mail — pulando envio.")
        return
    body = {"sender": {"email": remet, "name": "Verificador PA API - Tênis Ideal"},
            "to": [{"email": email}], "subject": assunto, "htmlContent": html}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                 data=json.dumps(body).encode(),
                                 headers={"api-key": key, "Content-Type": "application/json",
                                          "accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30, context=SSL_CTX):
        print("✅ E-mail enviado.")


def main():
    cid = os.environ.get("AMAZON_CREATORS_CLIENT_ID", "")
    csec = os.environ.get("AMAZON_CREATORS_CLIENT_SECRET", "")
    if not cid or not csec:
        raise SystemExit("Defina AMAZON_CREATORS_CLIENT_ID e AMAZON_CREATORS_CLIENT_SECRET.")

    status, tok = post_json(TOKEN_URL, {
        "grant_type": "client_credentials",
        "client_id": cid,
        "client_secret": csec,
        "scope": "creatorsapi::default",
    }, {})
    if status != 200 or "access_token" not in tok:
        print(f"❌ Falha no token (HTTP {status}): {json.dumps(tok)[:300]}")
        enviar_email("⚠️ PA API: problema nas credenciais",
                     f"<p>O pedido de token da Creators API falhou (HTTP {status}). "
                     f"Confira as credenciais no painel de Associados.</p>")
        raise SystemExit(1)
    print("🔑 Token obtido.")

    asins = asins_do_catalogo()
    status, resp = post_json(GETITEMS_URL, {
        "itemIds": asins,
        "itemIdType": "ASIN",
        "marketplace": MARKETPLACE,
        "partnerTag": PARTNER_TAG,
        "resources": ["itemInfo.title", "offersV2.listings.price",
                      "offersV2.listings.isBuyBoxWinner"],
    }, {"Authorization": f"Bearer {tok['access_token']}", "x-marketplace": MARKETPLACE})

    if status == 200:
        itens = (resp.get("itemsResult") or resp.get("itemResults") or {}).get("items", [])
        linhas = []
        for it in itens:
            titulo = (((it.get("itemInfo") or {}).get("title") or {}).get("displayValue")) or it.get("asin", "?")
            listings = ((it.get("offersV2") or {}).get("listings")) or []
            preco = ((listings[0].get("price") or {}).get("money") or {}).get("displayAmount") if listings else "sem oferta"
            linhas.append(f"{titulo[:60]}: {preco}")
            print(f"  🛒 {titulo[:60]}: {preco}")
        hoje = datetime.date.today().strftime("%d/%m")
        enviar_email(f"🎉 PA API da Amazon LIBERADA — {hoje}",
                     "<p style='font-family:sans-serif'>🎉 A sua conta atingiu a elegibilidade e a "
                     "<b>PA API via Creators API está funcionando</b>! Teste real de preços:</p><ul>" +
                     "".join(f"<li>{l}</li>" for l in linhas) +
                     "</ul><p style='font-family:sans-serif'>Próximo passo: pedir ao Claude para ativar o "
                     "atualizador diário de preços da Amazon (atualizar_precos_amazon.py).</p>")
        print("🎉 ELEGÍVEL — PA API funcionando!")
        return

    razao = resp.get("reason", "")
    if status == 403 and razao == "AssociateNotEligible":
        print("⏳ Ainda não elegível (precisa de 10 vendas qualificadas nos últimos 30 dias). "
              "Nova tentativa na próxima semana.")
        return

    print(f"❌ Erro inesperado (HTTP {status}): {json.dumps(resp)[:400]}")
    enviar_email("⚠️ PA API: erro inesperado no teste semanal",
                 f"<p>GetItems retornou HTTP {status}, reason '{razao}'. "
                 f"Corpo: <code>{json.dumps(resp)[:500]}</code></p>")
    raise SystemExit(1)


if __name__ == "__main__":
    main()
