#!/usr/bin/env python3
"""Atualiza o preco_netshoes da planilha usando o PRODUCT CATALOG oficial da Rakuten (Netshoes).

Fonte: FTP aftp.linksynergy.com, arquivo MID_SID_mp.txt.gz (MID 43984 = Netshoes WL).
Formato: texto separado por "|", 1 linha por TAMANHO; HDR na 1ª linha e TRL na última.
Campos usados: [1] nome, [2] código do produto + tamanho (ex.: FB9-8787-036-39),
               [13] preço, [22] disponibilidade (in-stock).

Casamento com a planilha: pelo CÓDIGO DO PRODUTO que já está na URL do link_netshoes
(ex.: .../FB9-8787-036...). É exato — não depende de nome.
Preço: menor preço entre os tamanhos em estoque ("a partir de"); a Netshoes é marketplace e
cada tamanho pode ter vendedor e preço diferentes.

Guardas: leitura fora de 0.5x–1.8x do preço atual é descartada (vai no e-mail para conferir);
diferença <= R$2 não mexe. DRY_RUN=1 simula.
Env: RAKUTEN_FTP_USER, RAKUTEN_FTP_PASS (obrigatórias); BREVO_API_KEY, EMAIL_CUPONS,
EMAIL_REMETENTE (opcionais, e-mail de resumo).
"""
import os
import re
import io
import ssl
import json
import gzip
import time
import datetime
import urllib.parse
import urllib.request
from ftplib import FTP

import gspread
from google.oauth2.service_account import Credentials

SHEET_ID = "1SrOeEOwQsR5BcNcVni0W20c5npazOn5iKHpIr3Zy42Y"
ABA = "Catálogo"
FTP_HOST = "aftp.linksynergy.com"
MID = "43984"      # Netshoes
SID = "4687065"    # canal Tênis Ideal na Rakuten

RATIO_LO, RATIO_HI = 0.5, 1.8
ABS_MIN = 2.0
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"
RE_CODIGO = re.compile(r"([A-Z0-9]{3}-[A-Z0-9]{4}-[A-Z0-9]{3})")

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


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


def baixar_feed():
    usuario = os.environ.get("RAKUTEN_FTP_USER", "")
    senha = os.environ.get("RAKUTEN_FTP_PASS", "")
    if not usuario or not senha:
        raise SystemExit("Defina RAKUTEN_FTP_USER e RAKUTEN_FTP_PASS.")
    buf = io.BytesIO()
    for tentativa in range(1, 4):
        try:
            ftp = FTP(FTP_HOST, timeout=180)
            ftp.login(usuario, senha)
            ftp.voidcmd("TYPE I")  # binário: ASCII corrompe o .gz
            ftp.retrbinary(f"RETR {MID}_{SID}_mp.txt.gz", buf.write)
            ftp.quit()
            break
        except Exception as e:
            print(f"  ⚠️ FTP falhou (tentativa {tentativa}/3): {type(e).__name__} {str(e)[:80]}")
            if tentativa == 3:
                raise
            buf = io.BytesIO()
            time.sleep(30 * tentativa)
    print(f"  📥 feed baixado: {buf.tell() / 1e6:.1f} MB")
    buf.seek(0)
    return gzip.GzipFile(fileobj=buf)


def precos_por_codigo(codigos_alvo):
    """Lê o feed em streaming e devolve {codigo: (menor_preco_em_estoque, nome)}."""
    melhor = {}
    total = 0
    for linha_bytes in baixar_feed():
        p = linha_bytes.decode("utf-8", "ignore").split("|")
        if len(p) < 23 or p[0] in ("HDR", "TRL"):
            continue
        total += 1
        codigo = p[2][:12]
        if codigo not in codigos_alvo or p[22].strip() != "in-stock":
            continue
        preco = _num(p[13])
        if preco and (codigo not in melhor or preco < melhor[codigo][0]):
            melhor[codigo] = (preco, p[1].strip())
    print(f"  📦 Netshoes: {total} itens no feed | {len(melhor)}/{len(codigos_alvo)} produtos da planilha encontrados")
    return melhor


def conectar():
    creds = Credentials.from_service_account_file(
        "credenciais.json", scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return gspread.authorize(creds).open_by_key(SHEET_ID).worksheet(ABA)


def enviar_email(mudancas, descartados, nao_achados):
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
    html = (f"<p style='font-family:sans-serif'>🛍️ Catálogo oficial da Netshoes (Rakuten): atualizei "
            f"<b>{len(mudancas)} preço(s)</b> na planilha ({hoje}):</p>"
            f"<table style='font-family:sans-serif;font-size:14px;border-collapse:collapse'>{linhas}</table>")
    if descartados:
        html += ("<p style='font-family:sans-serif;margin-top:16px'>⚠️ <b>Para conferir manualmente</b> "
                 "(diferença grande demais para o robô mexer sozinho):</p><ul style='font-family:sans-serif'>" +
                 "".join(f"<li>{n}: planilha R$ {a:.2f} vs feed R$ {f:.2f}</li>" for n, a, f in descartados) +
                 "</ul>")
    if nao_achados:
        html += (f"<p style='font-family:sans-serif;color:#666;font-size:13px'>{len(nao_achados)} produto(s) "
                 f"não estão no feed hoje (provavelmente esgotados ou fora de linha): "
                 f"{', '.join(nao_achados[:15])}</p>")
    body = {"sender": {"email": remet, "name": "Preços Netshoes - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"🛍️ {len(mudancas)} preço(s) Netshoes atualizados — {hoje}",
            "htmlContent": html}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                 data=json.dumps(body).encode(),
                                 headers={"api-key": key, "Content-Type": "application/json",
                                          "accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30, context=SSL_CTX):
        print("✅ E-mail enviado.")


def main():
    ws = conectar()
    valores = ws.get_all_values()
    col = {nome: i for i, nome in enumerate(valores[0])}
    for obrig in ("marca", "nome", "ativo", "link_netshoes", "preco_netshoes"):
        if obrig not in col:
            raise SystemExit(f"Coluna '{obrig}' não encontrada na aba {ABA}.")

    # linhas da planilha com link Netshoes -> código do produto
    alvos = []
    for i, row in enumerate(valores[1:], start=2):
        def cel(c):
            idx = col[c]
            return row[idx].strip() if idx < len(row) else ""
        if cel("ativo").lower() != "sim":
            continue
        link = urllib.parse.unquote(cel("link_netshoes"))
        m = RE_CODIGO.search(link) if link and link != "-" else None
        if m:
            alvos.append((i, f"{cel('marca')} {cel('nome')}", m.group(1), _num(cel("preco_netshoes"))))
    print(f"🔎 {len(alvos)} links Netshoes na planilha")

    feed = precos_por_codigo({a[2] for a in alvos})

    mudancas, updates, descartados, nao_achados = [], [], [], []
    for linha, nome, codigo, atual in alvos:
        if codigo not in feed:
            nao_achados.append(nome)
            continue
        vivo, nome_feed = feed[codigo]
        if atual:
            ratio = vivo / atual
            if ratio < RATIO_LO or ratio > RATIO_HI:
                print(f"  ⚠️ descartado (implausível): {nome} R${atual:.2f} -> R${vivo:.2f}")
                descartados.append((nome, atual, vivo))
                continue
            if abs(vivo - atual) <= ABS_MIN:
                continue
        mudancas.append((nome, atual or 0.0, vivo))
        updates.append(gspread.Cell(row=linha, col=col["preco_netshoes"] + 1, value=fmt_preco(vivo)))
        print(f"  💾 {nome}: R${(atual or 0):.2f} -> R${vivo:.2f}  [{nome_feed[:50]}]")

    print(f"\nAtualizações: {len(mudancas)} | descartados: {len(descartados)} | fora do feed: {len(nao_achados)}")
    if updates and not DRY_RUN:
        for tentativa in range(1, 4):
            try:
                ws = conectar() if tentativa > 1 else ws
                ws.update_cells(updates, value_input_option="USER_ENTERED")
                print(f"✅ {len(updates)} célula(s) atualizadas na planilha.")
                break
            except Exception as e:
                print(f"  ⚠️ gravação falhou (tentativa {tentativa}/3): {type(e).__name__}")
                if tentativa == 3:
                    raise
                time.sleep(30 * tentativa)
    elif updates:
        print("(DRY_RUN=1 — nada foi escrito na planilha)")
    if not DRY_RUN:
        enviar_email(mudancas, descartados, nao_achados)


if __name__ == "__main__":
    main()
