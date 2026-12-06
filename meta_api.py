#!/usr/bin/env python3
"""Cliente mínimo da Instagram API (Meta) para publicação.

Aceita os dois tipos de token, escolhendo o host pelo formato:
- Token de USUÁRIO DO SISTEMA (começa com "EAA"), gerado pelo login unificado
  (Login do Facebook para Empresas) do app de um portfólio: usa
  graph.facebook.com e NÃO expira. É o token em uso desde 12/2026.
- Token do login do Instagram (graph.instagram.com): vale 60 dias e é renovado
  por renovar_token() (workflow quinzenal verificar-token-meta.yml).
META_GRAPH_URL, se definido, força o host.

Fluxo da API (v24.0): criar container de mídia -> aguardar processamento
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

GRAPH = os.environ.get("META_GRAPH_URL", "https://graph.instagram.com/v24.0")
GRAPH_FACEBOOK = "https://graph.facebook.com/v24.0"
REFRESH_URL = "https://graph.instagram.com/refresh_access_token"
TENTATIVAS_STATUS = 30   # x 10s = até 5 min de processamento (Reels demoram)
INTERVALO_STATUS = 10


class MetaApiErro(Exception):
    pass


def token_de_sistema(token):
    """Token de usuário do sistema (login unificado): começa com EAA, não expira."""
    return (token or "").startswith("EAA")


def _graph(token):
    if os.environ.get("META_GRAPH_URL"):
        return os.environ["META_GRAPH_URL"]
    return GRAPH_FACEBOOK if token_de_sistema(token) else GRAPH


def _sem_token(texto, params):
    """Tira o token de mensagens de erro (a Meta às vezes ecoa o token)."""
    tok = (params or {}).get("access_token")
    return texto.replace(tok, "<token>") if tok else texto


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
        corpo = _sem_token(e.read().decode("utf-8", "replace"), params)[:400]
        raise MetaApiErro(f"HTTP {e.code}: {corpo}") from e
    except Exception as e:
        raise MetaApiErro(_sem_token(f"falha de rede: {e}", params)) from e


def _criar_container(ig_user_id, token, params):
    params = dict(params, access_token=token)
    d = _http(f"{_graph(token)}/{ig_user_id}/media", params)
    cid = d.get("id")
    if not cid:
        raise MetaApiErro(f"container sem id: {d}")
    return cid


def _aguardar(container_id, token):
    """Espera o container ficar FINISHED (Reels/imagens processam async)."""
    for _ in range(TENTATIVAS_STATUS):
        d = _http(f"{_graph(token)}/{container_id}", {"fields": "status_code",
                                              "access_token": token}, metodo="GET")
        status = d.get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise MetaApiErro(f"container {container_id} com status {status}")
        time.sleep(INTERVALO_STATUS)
    raise MetaApiErro(f"container {container_id} não processou a tempo")


def _publicar(ig_user_id, token, container_id):
    d = _http(f"{_graph(token)}/{ig_user_id}/media_publish",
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


def validar_token_sistema(token):
    """Confere se o token de usuário do sistema ainda vale. Retorna o id."""
    d = _http(f"{GRAPH_FACEBOOK}/me", {"fields": "id", "access_token": token},
              metodo="GET")
    if not d.get("id"):
        raise MetaApiErro("token sem id na resposta")
    return d["id"]
