#!/usr/bin/env python3
"""Cliente mínimo da TikTok Content Posting API (modo inbox/rascunho).

Sem auditoria da ByteDance, apps só podem enviar vídeo como RASCUNHO:
ele chega na caixa de entrada do app do TikTok e a dona confirma em 2 toques.
Fluxo: renovar access token (expira em 24h; o refresh dura ~1 ano) ->
inbox/video/init com PULL_FROM_URL (o TikTok baixa o vídeo da nossa URL).

Todo acesso de rede passa por _http() (monkeypatchável nos testes).
"""
import json
import urllib.parse
import urllib.request

BASE = "https://open.tiktokapis.com/v2"


class TikTokErro(Exception):
    pass


def _http(url, payload=None, headers=None, form=False):
    """POST JSON (ou form-urlencoded). Retorna o JSON da resposta."""
    if form:
        dados = urllib.parse.urlencode(payload or {}).encode()
        tipo = "application/x-www-form-urlencoded"
    else:
        dados = json.dumps(payload or {}).encode()
        tipo = "application/json; charset=utf-8"
    todas = {"Content-Type": tipo}
    todas.update(headers or {})
    req = urllib.request.Request(url, data=dados, headers=todas, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        corpo = e.read().decode("utf-8", "replace")[:400]
        raise TikTokErro(f"HTTP {e.code}: {corpo}") from e
    except Exception as e:
        raise TikTokErro(f"falha de rede: {e}") from e


def renovar_access_token(client_key, client_secret, refresh_token):
    """Access tokens do TikTok expiram em 24h — renovamos a cada execução."""
    d = _http(f"{BASE}/oauth/token/",
              {"client_key": client_key, "client_secret": client_secret,
               "grant_type": "refresh_token", "refresh_token": refresh_token},
              form=True)
    if not d.get("access_token"):
        raise TikTokErro(f"refresh falhou: {d}")
    return d


def enviar_rascunho(access_token, url_video, titulo):
    """Envia o vídeo como rascunho (inbox). Retorna o publish_id."""
    d = _http(f"{BASE}/post/publish/inbox/video/init/",
              {"source_info": {"source": "PULL_FROM_URL", "video_url": url_video},
               "post_info": {"title": titulo[:150]}},
              headers={"Authorization": f"Bearer {access_token}"})
    erro = (d.get("error") or {}).get("code", "ok")
    pid = (d.get("data") or {}).get("publish_id")
    if erro != "ok" or not pid:
        raise TikTokErro(f"init falhou: {d.get('error')}")
    return pid
