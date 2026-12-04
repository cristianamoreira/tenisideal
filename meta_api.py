#!/usr/bin/env python3
"""Cliente mínimo da Instagram API com login do Instagram (Meta) para publicação.

Usa graph.instagram.com: o token vem do login direto do @tenisideal_br e NÃO
depende de Página do Facebook vinculada. O token de longa duração vale 60 dias
e é renovado por renovar_token() (workflow quinzenal verificar-token-meta.yml).

Fluxo da API (v21.0): criar container de mídia -> aguardar processamento
(status_code FINISHED) -> media_publish. Carrossel: containers filhos
(is_carousel_item) -> container CAROUSEL com children -> publish.

Todo acesso de rede passa por _http() (único ponto, monkeypatchável).
As URLs de mídia precisam ser PÚBLICAS (a Meta baixa de lá).
"""
import os
import json
import time
import urllib.parse
import urllib.request

GRAPH = os.environ.get("META_GRAPH_URL", "https://graph.instagram.com/v21.0")
REFRESH_URL = "https://graph.instagram.com/refresh_access_token"
TENTATIVAS_STATUS = 30   # x 10s = até 5 min de processamento (Reels demoram)
INTERVALO_STATUS = 10


class MetaApiErro(Exception):
    pass


def _http(url, params=None, metodo="POST"):
    """Chama a Graph API. Retorna o JSON. Erros HTTP viram MetaApiErro."""
    dados = urllib.parse.urlencode(params or {}).encode() if metodo == "POST" else None
    if metodo == "GET" and params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=dados, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        corpo = e.read().decode("utf-8", "replace")[:400]
        raise MetaApiErro(f"HTTP {e.code}: {corpo}") from e
    except Exception as e:
        raise MetaApiErro(f"falha de rede: {e}") from e


def _criar_container(ig_user_id, token, params):
    params = dict(params, access_token=token)
    d = _http(f"{GRAPH}/{ig_user_id}/media", params)
    cid = d.get("id")
    if not cid:
        raise MetaApiErro(f"container sem id: {d}")
    return cid


def _aguardar(container_id, token):
    """Espera o container ficar FINISHED (Reels/imagens processam async)."""
    for _ in range(TENTATIVAS_STATUS):
        d = _http(f"{GRAPH}/{container_id}", {"fields": "status_code",
                                              "access_token": token}, metodo="GET")
        status = d.get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise MetaApiErro(f"container {container_id} com status {status}")
        time.sleep(INTERVALO_STATUS)
    raise MetaApiErro(f"container {container_id} não processou a tempo")


def _publicar(ig_user_id, token, container_id):
    d = _http(f"{GRAPH}/{ig_user_id}/media_publish",
              {"creation_id": container_id, "access_token": token})
    pid = d.get("id")
    if not pid:
        raise MetaApiErro(f"publish sem id: {d}")
    return pid


def publicar_imagem(ig_user_id, token, url_imagem, legenda):
    cid = _criar_container(ig_user_id, token,
                           {"image_url": url_imagem, "caption": legenda})
    _aguardar(cid, token)
    return _publicar(ig_user_id, token, cid)


def publicar_carrossel(ig_user_id, token, urls, legenda):
    if not 2 <= len(urls) <= 10:
        raise MetaApiErro(f"carrossel precisa de 2 a 10 imagens (veio {len(urls)})")
    filhos = [_criar_container(ig_user_id, token,
                               {"image_url": u, "is_carousel_item": "true"})
              for u in urls]
    cid = _criar_container(ig_user_id, token,
                           {"media_type": "CAROUSEL", "children": ",".join(filhos),
                            "caption": legenda})
    _aguardar(cid, token)
    return _publicar(ig_user_id, token, cid)


def publicar_reel(ig_user_id, token, url_video, legenda):
    cid = _criar_container(ig_user_id, token,
                           {"media_type": "REELS", "video_url": url_video,
                            "caption": legenda})
    _aguardar(cid, token)
    return _publicar(ig_user_id, token, cid)


def renovar_token(token):
    """Renova o token de longa duração do Instagram (precisa ter >= 24h).

    Retorna (novo_token, expires_in_segundos). O novo token pode ser igual
    ou diferente do atual; quem chama deve salvar se mudou.
    """
    d = _http(REFRESH_URL, {"grant_type": "ig_refresh_token",
                            "access_token": token}, metodo="GET")
    novo = d.get("access_token")
    if not novo:
        raise MetaApiErro("renovação sem access_token na resposta")
    return novo, int(d.get("expires_in") or 0)
