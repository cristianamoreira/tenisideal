#!/usr/bin/env python3
"""Atualiza preços de Nike/Adidas/Mizuno/Olympikus na planilha usando o PRODUCT FEED da Awin.

É a fonte OFICIAL do afiliado (sem scraping, sem bloqueio) e roda de qualquer lugar,
inclusive GitHub Actions. Fluxo:

  feed Awin (CSV.gz por anunciante) -> casa produto com a linha da planilha -> corrige preco_loja_oficial

Casamento planilha x feed:
- normaliza nomes (minúsculas, sem acento, sem palavras genéricas tipo "tênis"/marca/gênero)
- exige TODOS os tokens do nome da planilha dentro do nome do produto do feed
- respeita o gênero (coluna sexo) quando o nome do feed declara Masculino/Feminino
- entre vários candidatos, vence o de nome mais curto (evita variantes "EasyOn"/"Premium")
- guardas: leitura fora de 0.5x–1.8x do preço atual é descartada; diferença <= R$2 não mexe

Env: AWIN_FEED_API_KEY (obrigatória), DRY_RUN=1 simula, VERBOSO=1 detalha.
Secrets de e-mail (opcionais): BREVO_API_KEY, EMAIL_CUPONS, EMAIL_REMETENTE.
"""
import os
import io
import csv
import ssl
import gzip
import json
import datetime
import unicodedata
import urllib.request

import gspread
from google.oauth2.service_account import Credentials

SHEET_ID = "1SrOeEOwQsR5BcNcVni0W20c5npazOn5iKHpIr3Zy42Y"
ABA = "Catálogo"
PUBLISHER_ID = "2800712"

# marca na planilha -> nome do anunciante na lista de feeds da Awin
# SÓ Nike e Adidas: são as lojas que bloqueiam navegador. Mizuno e Olympikus ficam com o
# agente de navegador (atualizar_precos.py), que lê o preço PROMOCIONAL do site ao vivo —
# o feed da Awin pode demorar a refletir promoções (visto em 01/12: feed 399 vs site 339).
ANUNCIANTES = {
    "NIKE": "Nike BR",
    "ADIDAS": "adidas BR",
}

RATIO_LO, RATIO_HI = 0.5, 1.8
ABS_MIN = 2.0
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"
VERBOSO = os.environ.get("VERBOSO", "") == "1"

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

PALAVRAS_IGNORADAS = {"tenis", "tênis", "nike", "adidas", "mizuno", "olympikus",
                      "masculino", "feminino", "unissex", "de", "para", "corrida", "-"}

# Extras tolerados no nome do produto do feed além do nome da planilha: partes "decorativas"
# do nome completo (air/zoom/wave), cores e tamanhos. Um extra fora desta lista indica OUTRA
# variante do modelo (EasyOn, Premium, Trail, ACG...) e o candidato é rejeitado.
EXTRAS_PERMITIDOS = {"air", "zoom", "zoomx", "wave", "gel", "boost", "ultra", "dna",
                     "preto", "preta", "branco", "branca", "azul", "amarelo", "amarela",
                     "rosa", "laranja", "verde", "vermelho", "vermelha", "cinza", "grafite",
                     "chumbo", "bege", "prata", "dourado", "vinho", "coral", "lilas", "roxo",
                     "marinho", "royal", "limao", "pink", "off", "white", "black", "mulher", "homem"}


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "tenisideal-precos/1.0"})
    with urllib.request.urlopen(req, timeout=120, context=SSL_CTX) as r:
        dados = r.read()
    if dados[:2] == b"\x1f\x8b":
        dados = gzip.decompress(dados)
    return dados.decode("utf-8", "ignore")


def normalizar(texto):
    t = unicodedata.normalize("NFD", (texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return [p for p in t.replace("-", " ").split() if p and p not in PALAVRAS_IGNORADAS]


def genero_do_nome(nome_feed):
    n = nome_feed.lower()
    if "masculino" in n:
        return "masculino"
    if "feminino" in n:
        return "feminino"
    return None


def _num(v):
    v = (str(v) if v is not None else "").strip().replace("R$", "").strip()
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".")
    elif "," in v:
        v = v.replace(",", ".")
    try:
        f = float(v)
    except ValueError:
        return None
    return f if 30 < f < 10000 else None


def fmt_preco(f):
    return ("R$ %.2f" % f).replace(".", ",")


def carregar_feeds():
    """Baixa a lista de feeds e depois o feed de cada anunciante do catálogo."""
    chave = os.environ.get("AWIN_FEED_API_KEY", "")
    if not chave:
        raise SystemExit("Defina AWIN_FEED_API_KEY (chave da URL do Create-a-Feed).")
    lista_url = (f"https://ui.awin.com/productdata-darwin-download/publisher/"
                 f"{PUBLISHER_ID}/{chave}/1/feedList")
    lista = list(csv.DictReader(io.StringIO(baixar(lista_url))))
    produtos_por_marca = {}
    for marca, anunciante in ANUNCIANTES.items():
        feeds = [r for r in lista
                 if r["Advertiser Name"] == anunciante and r["Membership Status"] == "active"]
        produtos = []
        for f in feeds:
            try:
                corpo = baixar(f["URL"])
            except Exception as e:
                print(f"  ⚠️ feed {anunciante}/{f['Feed ID']}: {type(e).__name__}")
                continue
            for row in csv.DictReader(io.StringIO(corpo)):
                preco = _num(row.get("search_price"))
                nome = row.get("product_name", "")
                if preco and nome:
                    produtos.append((nome, normalizar(nome), genero_do_nome(nome), preco))
        produtos_por_marca[marca] = produtos
        print(f"  📦 {anunciante}: {len(produtos)} produtos com preço")
    return produtos_por_marca


def casar(nome_planilha, sexo_planilha, produtos):
    """Encontra o produto do feed que corresponde à linha da planilha."""
    alvo = normalizar(nome_planilha)
    if not alvo:
        return None
    sexos = [s.strip().lower() for s in (sexo_planilha or "").split("|") if s.strip()]
    finalistas = []
    for nome, tokens, genero, preco in produtos:
        if not all(t in tokens for t in alvo):
            continue
        if genero and sexos and genero not in sexos:
            continue
        extras = [t for t in tokens if t not in alvo]
        # extra desconhecido (que não é decorativo, cor ou tamanho) = outra variante do modelo
        if any(not t.isdigit() and t not in EXTRAS_PERMITIDOS for t in extras):
            continue
        finalistas.append((nome, preco))
    if not finalistas:
        return None
    # cores do mesmo modelo têm preços diferentes -> usa o MENOR disponível ("a partir de");
    # o site já avisa que preços podem variar na loja
    nome, preco = min(finalistas, key=lambda x: x[1])
    return nome, preco


def conectar():
    creds = Credentials.from_service_account_file(
        "credenciais.json", scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return gspread.authorize(creds).open_by_key(SHEET_ID).worksheet(ABA)


def enviar_email(mudancas, descartados=()):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    remet = os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br"
    if not key or not email or not (mudancas or descartados):
        return
    hoje = datetime.date.today().strftime("%d/%m")
    linhas = "".join(
        f"<tr><td style='padding:6px 10px;border-bottom:1px solid #eee'>{nome}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee'>era R$ {antes:.2f}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee;color:#080'><b>agora R$ {agora:.2f}</b></td></tr>"
        for nome, antes, agora in mudancas)
    html = (f"<p style='font-family:sans-serif'>🛰️ Feed oficial da Awin: atualizei "
            f"<b>{len(mudancas)} preço(s)</b> de loja oficial na planilha ({hoje}):</p>"
            f"<table style='font-family:sans-serif;font-size:14px;border-collapse:collapse'>{linhas}</table>")
    if descartados:
        itens = "".join(
            f"<li>{nome}: planilha R$ {antes:.2f} vs feed R$ {feed:.2f}</li>"
            for nome, antes, feed in descartados)
        html += (f"<p style='font-family:sans-serif;margin-top:16px'>⚠️ <b>{len(descartados)} caso(s) para "
                 f"conferir manualmente</b> (diferença grande demais para o robô mexer sozinho — "
                 f"pode ser fim de promoção ou produto errado):</p>"
                 f"<ul style='font-family:sans-serif;font-size:14px'>{itens}</ul>")
    body = {"sender": {"email": remet, "name": "Preços via Awin - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"🛰️ {len(mudancas)} preço(s) oficiais atualizados via Awin — {hoje}",
            "htmlContent": html}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                 data=json.dumps(body).encode(),
                                 headers={"api-key": key, "Content-Type": "application/json",
                                          "accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30, context=SSL_CTX):
        print(f"✅ E-mail enviado ({len(mudancas)} atualizações).")


def main():
    print("🛰️ Baixando feeds da Awin...")
    feeds = carregar_feeds()

    ws = conectar()
    valores = ws.get_all_values()
    col = {nome: i for i, nome in enumerate(valores[0])}
    for obrig in ("marca", "nome", "ativo", "preco_loja_oficial"):
        if obrig not in col:
            raise SystemExit(f"Coluna '{obrig}' não encontrada na aba {ABA}.")

    mudancas, updates, descartados = [], [], []
    for i, row in enumerate(valores[1:], start=2):
        def cel(c):
            idx = col[c]
            return row[idx].strip() if idx < len(row) else ""
        if cel("ativo").lower() != "sim" or not cel("nome"):
            continue
        marca = cel("marca").upper()
        if marca not in feeds or not feeds[marca]:
            continue
        resultado = casar(cel("nome"), cel("sexo") if "sexo" in col else "", feeds[marca])
        if not resultado:
            if VERBOSO:
                print(f"  [sem par no feed] {marca} {cel('nome')}")
            continue
        nome_feed, vivo = resultado
        atual = _num(cel("preco_loja_oficial"))
        if atual:
            ratio = vivo / atual
            if ratio < RATIO_LO or ratio > RATIO_HI:
                print(f"  ⚠️ descartado (implausível): {marca} {cel('nome')} R${atual:.2f} -> R${vivo:.2f} [{nome_feed[:50]}]")
                descartados.append((f"{marca} {cel('nome')}", atual, vivo))
                continue
            if abs(vivo - atual) <= ABS_MIN:
                continue
        mudancas.append((f"{marca} {cel('nome')}", atual or 0.0, vivo))
        updates.append(gspread.Cell(row=i, col=col["preco_loja_oficial"] + 1, value=fmt_preco(vivo)))
        print(f"  💾 {marca} {cel('nome')}: R${(atual or 0):.2f} -> R${vivo:.2f}  [{nome_feed[:55]}]")

    print(f"\nAtualizações: {len(mudancas)}")
    if updates and not DRY_RUN:
        ws.update_cells(updates, value_input_option="USER_ENTERED")
        print(f"✅ {len(updates)} célula(s) atualizadas na planilha.")
    elif updates:
        print("(DRY_RUN=1 — nada foi escrito na planilha)")
    if not DRY_RUN:
        enviar_email(mudancas, descartados)


if __name__ == "__main__":
    main()
