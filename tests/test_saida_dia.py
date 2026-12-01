# tests/test_saida_dia.py
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import saida_dia


def test_roundtrip(tmp_path):
    caminho = str(tmp_path / "saida.json")
    saida_dia.escrever_saida("arte", ["arte_destaque.png"], "legenda x", "Destaque",
                             caminho=caminho)
    d = saida_dia.ler_saida(caminho)
    assert d == {"tipo": "arte", "arquivos": ["arte_destaque.png"],
                 "legenda": "legenda x", "assunto": "Destaque"}


def test_ler_inexistente_devolve_none(tmp_path):
    assert saida_dia.ler_saida(str(tmp_path / "nada.json")) is None


def test_mover_para_posts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "arte_x.png").write_bytes(b"png")
    caminho = str(tmp_path / "saida.json")
    saida_dia.escrever_saida("arte", ["arte_x.png"], "leg", "A", caminho=caminho)
    novos = saida_dia.mover_para_posts("2026-11-13", caminho=caminho)
    assert novos == [os.path.join("posts", "2026-11-13", "arte_x.png")]
    assert os.path.exists(novos[0])
    assert saida_dia.ler_saida(caminho)["arquivos"] == novos
