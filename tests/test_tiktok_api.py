# tests/test_tiktok_api.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import tiktok_api


class FakeHttp:
    def __init__(self, respostas):
        self.chamadas = []
        self.respostas = list(respostas)

    def __call__(self, url, payload=None, headers=None, form=False):
        self.chamadas.append((url, payload, headers or {}, form))
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_renovar_access_token(monkeypatch):
    fake = FakeHttp([{"access_token": "novo", "refresh_token": "r2", "expires_in": 86400}])
    monkeypatch.setattr(tiktok_api, "_http", fake)
    d = tiktok_api.renovar_access_token("ck", "cs", "r1")
    assert d["access_token"] == "novo"
    url, payload, _, form = fake.chamadas[0]
    assert "oauth/token" in url and form is True
    assert payload["grant_type"] == "refresh_token" and payload["refresh_token"] == "r1"


def test_renovar_sem_token_na_resposta(monkeypatch):
    monkeypatch.setattr(tiktok_api, "_http", FakeHttp([{"error": "invalid_grant"}]))
    with pytest.raises(tiktok_api.TikTokErro):
        tiktok_api.renovar_access_token("ck", "cs", "r1")


def test_enviar_rascunho(monkeypatch):
    fake = FakeHttp([{"data": {"publish_id": "pub77"}, "error": {"code": "ok"}}])
    monkeypatch.setattr(tiktok_api, "_http", fake)
    pid = tiktok_api.enviar_rascunho("tok", "https://s/v.mp4", "título do vídeo")
    assert pid == "pub77"
    url, payload, headers, form = fake.chamadas[0]
    assert "inbox/video/init" in url
    assert payload["source_info"]["source"] == "PULL_FROM_URL"
    assert payload["source_info"]["video_url"] == "https://s/v.mp4"
    assert headers["Authorization"] == "Bearer tok"


def test_enviar_rascunho_erro_da_api(monkeypatch):
    fake = FakeHttp([{"data": {}, "error": {"code": "spam_risk", "message": "x"}}])
    monkeypatch.setattr(tiktok_api, "_http", fake)
    with pytest.raises(tiktok_api.TikTokErro):
        tiktok_api.enviar_rascunho("tok", "https://s/v.mp4", "t")
