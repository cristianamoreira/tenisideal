# tests/test_meta_api.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import meta_api


class FakeHttp:
    """Grava chamadas e devolve respostas enfileiradas."""
    def __init__(self, respostas):
        self.chamadas = []
        self.respostas = list(respostas)

    def __call__(self, url, params=None, metodo="POST"):
        self.chamadas.append((url, params or {}, metodo))
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_publicar_imagem_cria_container_e_publica(monkeypatch):
    fake = FakeHttp([{"id": "cont1"}, {"status_code": "FINISHED"}, {"id": "post9"}])
    monkeypatch.setattr(meta_api, "_http", fake)
    post = meta_api.publicar_imagem("IG1", "TOK", "https://site/img.png", "legenda")
    assert post == "post9"
    url0, p0, _ = fake.chamadas[0]
    assert url0.endswith("/IG1/media")
    assert p0["image_url"] == "https://site/img.png" and p0["caption"] == "legenda"
    urlf, pf, _ = fake.chamadas[-1]
    assert urlf.endswith("/IG1/media_publish") and pf["creation_id"] == "cont1"


def test_publicar_carrossel_fluxo_completo(monkeypatch):
    fake = FakeHttp([{"id": "f1"}, {"id": "f2"},              # filhos
                     {"id": "carr"},                            # container carrossel
                     {"status_code": "FINISHED"},               # status
                     {"id": "post7"}])                          # publish
    monkeypatch.setattr(meta_api, "_http", fake)
    post = meta_api.publicar_carrossel("IG1", "TOK", ["https://s/1.png", "https://s/2.png"], "leg")
    assert post == "post7"
    assert fake.chamadas[0][1]["is_carousel_item"] == "true"
    assert fake.chamadas[2][1]["media_type"] == "CAROUSEL"
    assert fake.chamadas[2][1]["children"] == "f1,f2"


def test_publicar_carrossel_valida_quantidade(monkeypatch):
    monkeypatch.setattr(meta_api, "_http", FakeHttp([]))
    with pytest.raises(meta_api.MetaApiErro):
        meta_api.publicar_carrossel("IG1", "TOK", ["https://s/1.png"], "leg")  # < 2


def test_publicar_reel_espera_processamento(monkeypatch):
    fake = FakeHttp([{"id": "v1"},
                     {"status_code": "IN_PROGRESS"},
                     {"status_code": "FINISHED"},
                     {"id": "reel3"}])
    monkeypatch.setattr(meta_api, "_http", fake)
    monkeypatch.setattr(meta_api.time, "sleep", lambda s: None)
    post = meta_api.publicar_reel("IG1", "TOK", "https://s/v.mp4", "leg")
    assert post == "reel3"
    assert fake.chamadas[0][1]["media_type"] == "REELS"


def test_container_com_erro_vira_meta_api_erro(monkeypatch):
    fake = FakeHttp([{"id": "c1"}, {"status_code": "ERROR"}])
    monkeypatch.setattr(meta_api, "_http", fake)
    with pytest.raises(meta_api.MetaApiErro):
        meta_api.publicar_imagem("IG1", "TOK", "https://s/i.png", "leg")


def test_timeout_de_processamento(monkeypatch):
    fake = FakeHttp([{"id": "c1"}] + [{"status_code": "IN_PROGRESS"}] * 40)
    monkeypatch.setattr(meta_api, "_http", fake)
    monkeypatch.setattr(meta_api.time, "sleep", lambda s: None)
    with pytest.raises(meta_api.MetaApiErro):
        meta_api.publicar_imagem("IG1", "TOK", "https://s/i.png", "leg")
