# tests/test_publicar_redes.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import publicar_redes as pr


CFG_COMPLETA = dict(meta_token="TOK", ig_user_id="IG1", base_url="https://site",
                    tiktok_client_key="ck", tiktok_client_secret="cs",
                    tiktok_refresh_token="rt", dry_run=False)
CFG_SEM_TOKENS = dict(meta_token="", ig_user_id="", base_url="https://site",
                      tiktok_client_key="", tiktok_client_secret="",
                      tiktok_refresh_token="", dry_run=False)


def test_montar_urls_normaliza_caminhos():
    urls = pr.montar_urls(["banco_posts/c01/slide-01.png", "./arte.png"], "https://site")
    assert urls == ["https://site/banco_posts/c01/slide-01.png", "https://site/arte.png"]


def test_aguardar_urls_ok(monkeypatch):
    monkeypatch.setattr(pr, "_url_ok", lambda u: True)
    assert pr.aguardar_urls(["https://site/a.png"], tentativas=2, intervalo=0) is True


def test_aguardar_urls_desiste(monkeypatch):
    monkeypatch.setattr(pr, "_url_ok", lambda u: False)
    assert pr.aguardar_urls(["https://site/a.png"], tentativas=2, intervalo=0) is False


def test_publicar_carrossel_no_instagram(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: True)
    monkeypatch.setattr(pr.meta_api, "publicar_carrossel",
                        lambda ig, tok, urls, leg: "post55")
    saida = {"tipo": "carrossel_banco", "arquivos": ["banco_posts/c01/s1.png",
             "banco_posts/c01/s2.png"], "legenda": "leg", "assunto": "X"}
    r = pr.publicar(saida, CFG_COMPLETA)
    assert r["instagram"] == "post55"
    assert r["tiktok"] is None  # carrossel não vai pro TikTok


def test_publicar_video_vai_para_reel_e_tiktok(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: True)
    monkeypatch.setattr(pr.meta_api, "publicar_reel", lambda ig, tok, url, leg: "reel1")
    monkeypatch.setattr(pr.tiktok_api, "renovar_access_token",
                        lambda ck, cs, rt: {"access_token": "at"})
    monkeypatch.setattr(pr.tiktok_api, "enviar_rascunho", lambda at, url, t: "pub1")
    saida = {"tipo": "video", "arquivos": ["video_tiktok.mp4"], "legenda": "leg",
             "assunto": "Tema"}
    r = pr.publicar(saida, CFG_COMPLETA)
    assert r["instagram"] == "reel1" and r["tiktok"] == "pub1"


def test_sem_tokens_simula(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: True)
    saida = {"tipo": "arte", "arquivos": ["arte.png"], "legenda": "leg", "assunto": "A"}
    r = pr.publicar(saida, CFG_SEM_TOKENS)
    assert r["instagram"] == "SIMULADO"


def test_falha_da_api_nao_levanta_excecao(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: True)
    def explode(*a, **k):
        raise pr.meta_api.MetaApiErro("token inválido")
    monkeypatch.setattr(pr.meta_api, "publicar_imagem", explode)
    saida = {"tipo": "arte", "arquivos": ["arte.png"], "legenda": "leg", "assunto": "A"}
    r = pr.publicar(saida, CFG_COMPLETA)
    assert r["instagram"].startswith("FALHOU:")


def test_urls_fora_do_ar_falha_sem_excecao(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: False)
    saida = {"tipo": "arte", "arquivos": ["arte.png"], "legenda": "leg", "assunto": "A"}
    r = pr.publicar(saida, CFG_COMPLETA)
    assert r["instagram"].startswith("FALHOU:")


def test_saida_sem_arquivos_falha_sem_excecao():
    r = pr.publicar({"tipo": "arte", "arquivos": [], "legenda": "l", "assunto": "a"}, CFG_COMPLETA)
    assert r["instagram"].startswith("FALHOU:")


def test_excecao_inesperada_vira_falhou(monkeypatch):
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: True)
    monkeypatch.setattr(pr.meta_api, "publicar_imagem",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = pr.publicar({"tipo": "arte", "arquivos": ["a.png"], "legenda": "l", "assunto": "a"}, CFG_COMPLETA)
    assert r["instagram"].startswith("FALHOU:")


def test_so_tiktok_configurado_espera_deploy(monkeypatch):
    chamadas = []
    monkeypatch.setattr(pr, "aguardar_urls", lambda urls, **k: chamadas.append(urls) or True)
    monkeypatch.setattr(pr.tiktok_api, "renovar_access_token", lambda ck, cs, rt: {"access_token": "at"})
    monkeypatch.setattr(pr.tiktok_api, "enviar_rascunho", lambda at, url, t: "pub1")
    cfg = dict(CFG_COMPLETA, meta_token="", ig_user_id="")
    r = pr.publicar({"tipo": "video", "arquivos": ["v.mp4"], "legenda": "l", "assunto": "a"}, cfg)
    assert chamadas, "aguardar_urls deveria ter sido chamada"
    assert r["instagram"] == "SIMULADO" and r["tiktok"] == "pub1"


def test_montar_urls_nao_corroi_caminhos_com_pontos():
    assert pr.montar_urls([".hidden/a.png"], "https://s") == ["https://s/.hidden/a.png"]
