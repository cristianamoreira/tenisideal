#!/usr/bin/env python3
"""Publica o conteúdo do dia nas redes (Instagram via Graph API; vídeo também
vai ao TikTok como rascunho). Roda como step do conteudo-do-dia.yml, DEPOIS
do e-mail diário (que continua sendo o registro).

FAIL-OPEN: este script NUNCA falha o workflow. Sem tokens -> simula (dry-run).
Falha de API -> loga ::warning, manda e-mail "poste manualmente" e sai 0.

Dry-run local: python3 publicar_redes.py  (sem secrets, com saida_do_dia.json)
"""
import os
import sys
import json
import time
import base64
import datetime
import urllib.request

import saida_dia
import meta_api
import tiktok_api

RAIZ = os.path.dirname(os.path.abspath(__file__))


def carregar_cfg():
    return dict(
        meta_token=os.environ.get("META_ACCESS_TOKEN", ""),
        ig_user_id=os.environ.get("IG_USER_ID", ""),
        tiktok_client_key=os.environ.get("TIKTOK_CLIENT_KEY", ""),
        tiktok_client_secret=os.environ.get("TIKTOK_CLIENT_SECRET", ""),
        tiktok_refresh_token=os.environ.get("TIKTOK_REFRESH_TOKEN", ""),
        base_url=os.environ.get("BASE_URL", "https://tenisideal.com.br"),
        dry_run=os.environ.get("PUBLICAR_DRY_RUN", "") == "1",
    )


def montar_urls(arquivos, base_url):
    urls = []
    for a in arquivos:
        rel = os.path.relpath(a, RAIZ) if os.path.isabs(a) else a
        rel = rel.lstrip("./")
        urls.append(f"{base_url}/{rel}")
    return urls


def _url_ok(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except Exception:
        return False


def aguardar_urls(urls, tentativas=30, intervalo=10):
    """Espera o deploy do site servir todas as URLs (Netlify ~1-2 min)."""
    for i in range(tentativas):
        pendentes = [u for u in urls if not _url_ok(u)]
        if not pendentes:
            return True
        print(f"  deploy... {len(pendentes)} URL(s) pendente(s) (tentativa {i+1}/{tentativas})")
        time.sleep(intervalo)
    return False


def _instagram(saida, urls, cfg):
    if cfg["dry_run"] or not (cfg["meta_token"] and cfg["ig_user_id"]):
        print(f"[SIMULADO] Instagram {saida['tipo']}: {len(urls)} mídia(s), "
              f"legenda {len(saida['legenda'])} chars")
        for u in urls:
            print(f"  [SIMULADO] mídia: {u}")
        return "SIMULADO"
    try:
        if saida["tipo"] == "video":
            return meta_api.publicar_reel(cfg["ig_user_id"], cfg["meta_token"],
                                          urls[0], saida["legenda"])
        if len(urls) == 1:
            return meta_api.publicar_imagem(cfg["ig_user_id"], cfg["meta_token"],
                                            urls[0], saida["legenda"])
        return meta_api.publicar_carrossel(cfg["ig_user_id"], cfg["meta_token"],
                                           urls, saida["legenda"])
    except meta_api.MetaApiErro as e:
        return f"FALHOU: {e}"


def _tiktok(saida, urls, cfg):
    if saida["tipo"] != "video":
        return None
    if cfg["dry_run"] or not (cfg["tiktok_client_key"] and cfg["tiktok_client_secret"]
                              and cfg["tiktok_refresh_token"]):
        print(f"[SIMULADO] TikTok rascunho: {urls[0]}")
        return "SIMULADO"
    try:
        tok = tiktok_api.renovar_access_token(cfg["tiktok_client_key"],
                                              cfg["tiktok_client_secret"],
                                              cfg["tiktok_refresh_token"])
        return tiktok_api.enviar_rascunho(tok["access_token"], urls[0],
                                          saida["assunto"])
    except tiktok_api.TikTokErro as e:
        return f"FALHOU: {e}"


def publicar(saida, cfg):
    urls = montar_urls(saida["arquivos"], cfg["base_url"])
    simulando = cfg["dry_run"] or not (cfg["meta_token"] and cfg["ig_user_id"])
    if not simulando and not aguardar_urls(urls):
        msg = "FALHOU: mídia não ficou pública a tempo (deploy do site)"
        return {"instagram": msg, "tiktok": msg if saida["tipo"] == "video" else None}
    return {"instagram": _instagram(saida, urls, cfg),
            "tiktok": _tiktok(saida, urls, cfg)}


def _alertar_falha(resultado, saida):
    """E-mail 'poste manualmente' via Brevo. Também fail-open."""
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    if not key or not email:
        return
    falhas = {k: v for k, v in resultado.items() if v and str(v).startswith("FALHOU")}
    if not falhas:
        return
    corpo = "".join(f"<li><b>{k}</b>: {v}</li>" for k, v in falhas.items())
    body = {"sender": {"email": os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br",
                       "name": "Publicador - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"⚠️ Publicação automática falhou — {saida['assunto']} — "
                       f"{datetime.date.today().strftime('%d/%m')}",
            "htmlContent": (f"<p>A publicação automática de hoje falhou. "
                            f"<b>Poste manualmente</b> usando o e-mail do conteúdo do dia.</p>"
                            f"<ul>{corpo}</ul>")}
    try:
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                     data=json.dumps(body).encode(),
                                     headers={"api-key": key,
                                              "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=30):
            print("e-mail de alerta de falha enviado")
    except Exception as e:
        print(f"[alerta de falha não enviado] {e}", file=sys.stderr)


def main():
    saida = saida_dia.ler_saida()
    if not saida:
        print("Sem saida_do_dia.json — nada a publicar (dia de folga ou gerador falhou).")
        sys.exit(2)
    cfg = carregar_cfg()
    r = publicar(saida, cfg)
    print(f"📣 Resultado: {json.dumps(r, ensure_ascii=False)}")
    teve_falha = any(v and str(v).startswith("FALHOU") for v in r.values())
    if teve_falha:
        print(f"::warning::Publicação com falha: {r} — e-mail de alerta enviado; poste manualmente.")
        _alertar_falha(r, saida)
    sys.exit(0)


if __name__ == "__main__":
    main()
