#!/usr/bin/env python3
"""Contrato entre os geradores de conteúdo e o publicador de redes.

Cada gerador, ao final, grava saida_do_dia.json na raiz com o que produziu.
O publicar_redes.py (step seguinte do workflow) lê esse arquivo e publica.
"""
import os
import json

PADRAO = "saida_do_dia.json"


def escrever_saida(tipo, arquivos, legenda, assunto, caminho=PADRAO):
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump({"tipo": tipo, "arquivos": list(arquivos),
                   "legenda": legenda, "assunto": assunto},
                  f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"📤 saída do dia gravada: {caminho} ({tipo}, {len(arquivos)} arquivo(s))")


def ler_saida(caminho=PADRAO):
    if not os.path.exists(caminho):
        return None
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def mover_para_posts(data_str, caminho=PADRAO):
    """Copia a mídia do dia para posts/<data>/ (vira URL pública após o commit)
    e regrava a saída apontando para os novos caminhos. Retorna os caminhos."""
    import shutil
    s = ler_saida(caminho)
    if not s:
        return []
    destino_dir = os.path.join("posts", data_str)
    os.makedirs(destino_dir, exist_ok=True)
    novos = []
    for a in s["arquivos"]:
        destino = os.path.join(destino_dir, os.path.basename(a))
        shutil.copyfile(a, destino)
        novos.append(destino)
    escrever_saida(s["tipo"], novos, s["legenda"], s["assunto"], caminho=caminho)
    return novos
