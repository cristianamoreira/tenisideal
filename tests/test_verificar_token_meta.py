# tests/test_verificar_token_meta.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import meta_api
import verificar_token_meta as vt

DIA = 86400


def test_validade_longa_ok():
    ok, msg = vt.avaliar_validade(59 * DIA)
    assert ok is True and "59" in msg


def test_validade_curta_alerta():
    ok, msg = vt.avaliar_validade(3 * DIA)
    assert ok is False and "expira" in msg


def test_validade_ausente_alerta():
    ok, _ = vt.avaliar_validade(0)
    assert ok is False


def test_token_igual_nao_salva(monkeypatch):
    monkeypatch.setattr(meta_api, "renovar_token", lambda t: (t, 60 * DIA))
    salvos = []
    monkeypatch.setattr(vt, "_salvar_secret", lambda n: salvos.append(n) or True)
    ok, _ = vt.processar("TOK")
    assert ok is True and salvos == []


def test_token_novo_salva(monkeypatch):
    monkeypatch.setattr(meta_api, "renovar_token", lambda t: ("NOVO", 60 * DIA))
    salvos = []
    monkeypatch.setattr(vt, "_salvar_secret", lambda n: salvos.append(n) or True)
    ok, _ = vt.processar("TOK")
    assert ok is True and salvos == ["NOVO"]


def test_token_novo_sem_pat_alerta(monkeypatch, capsys):
    monkeypatch.setattr(meta_api, "renovar_token", lambda t: ("NOVO-SECRETO", 60 * DIA))
    monkeypatch.delenv("GH_PAT_SECRETS", raising=False)
    ok, msg = vt.processar("TOK")
    assert ok is False and "GH_PAT_SECRETS" in msg
    assert "NOVO-SECRETO" not in msg


def test_falha_na_renovacao_nao_lanca(monkeypatch):
    def falha(t):
        raise meta_api.MetaApiErro("HTTP 400: token inválido")
    monkeypatch.setattr(meta_api, "renovar_token", falha)
    ok, msg = vt.processar("TOK")
    assert ok is False and "falhou" in msg


def test_excecao_inesperada_nao_lanca(monkeypatch):
    def falha(t):
        raise ValueError("bug")
    monkeypatch.setattr(meta_api, "renovar_token", falha)
    ok, _ = vt.processar("TOK")
    assert ok is False


def test_renovar_token_chama_endpoint_do_instagram(monkeypatch):
    chamadas = []
    def fake_http(url, params=None, metodo="POST"):
        chamadas.append((url, params, metodo))
        return {"access_token": "NOVO", "token_type": "bearer", "expires_in": 5184000}
    monkeypatch.setattr(meta_api, "_http", fake_http)
    novo, exp = meta_api.renovar_token("TOK")
    assert (novo, exp) == ("NOVO", 5184000)
    url, params, metodo = chamadas[0]
    assert url == "https://graph.instagram.com/refresh_access_token"
    assert params == {"grant_type": "ig_refresh_token", "access_token": "TOK"}
    assert metodo == "GET"


def test_renovar_token_sem_access_token_erro(monkeypatch):
    monkeypatch.setattr(meta_api, "_http", lambda *a, **k: {"error": "x"})
    try:
        meta_api.renovar_token("TOK")
        assert False, "deveria lançar"
    except meta_api.MetaApiErro:
        pass


def test_graph_padrao_e_instagram():
    assert meta_api.GRAPH.startswith("https://graph.instagram.com/")
