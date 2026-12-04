#!/usr/bin/env python3
"""Agente de atualização de preços: lê o preço AO VIVO na página de cada loja e
CORRIGE a planilha (aba Catálogo) quando houver divergência confiável.

Fluxo diário (antes da sincronização das 11:00 UTC):
  loja (página do produto) -> planilha (colunas preco_*) -> [sync das 11:00] -> site

Reusa a extração segura do verificar_precos.py: só dados ESTRUTURADOS do produto
(JSON-LD, meta tags, caixa de compra da Amazon), nunca um "R$" solto da página.

Guardas anti-estrago:
- Leitura implausível (fora de 0.6x–1.7x do preço atual) é DESCARTADA (parcela/produto errado).
- Diferença pequena (<= R$2) não mexe (evita ruído de centavos).
- Loja que bloqueia robô (Nike/Adidas/Netshoes às vezes) simplesmente não retorna preço -> fica como está.
- DRY_RUN=1 só imprime o que faria, sem escrever na planilha.

Ao final envia e-mail (Brevo) com o resumo do que foi atualizado.
Secrets: GOOGLE_CREDENTIALS (via credenciais.json), BREVO_API_KEY, EMAIL_CUPONS, EMAIL_REMETENTE
"""
import os
import re
import json
import ssl
import datetime
import urllib.request
import concurrent.futures

import gspread
from google.oauth2.service_account import Credentials

SHEET_ID = "1SrOeEOwQsR5BcNcVni0W20c5npazOn5iKHpIr3Zy42Y"
ABA = "Catálogo"

# loja -> (coluna do link, coluna do preço)
LOJAS = {
    "oficial": ("link_loja_oficial", "preco_loja_oficial"),
    "amazon": ("link_amazon", "preco_amazon"),
    "netshoes": ("link_netshoes", "preco_netshoes"),
}

H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120 Safari/537.36", "Accept-Language": "pt-BR"}

RATIO_LO = 0.6   # fora dessa faixa a leitura é implausível -> descarta
RATIO_HI = 1.7
ABS_MIN = 2.0    # abaixo disso não vale mexer na planilha

DRY_RUN = os.environ.get("DRY_RUN", "") == "1"


def _num(v):
    v = (str(v) if v is not None else "").strip()
    v = v.replace("R$", "").strip()
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".")
    elif "," in v:
        v = v.replace(",", ".")
    try:
        f = float(v)
    except ValueError:
        return None
    if f > 6000:
        f = f / 100
    return f if 30 < f < 6000 else None


def preco_da_pagina(html):
    """Só preços ESTRUTURADOS do produto (mesma lógica do verificar_precos.py)."""
    fontes = [
        r'"price"\s*:\s*"?([\d.,]+)"?\s*,\s*"priceCurrency"',
        r'"priceCurrency"\s*:\s*"[^"]+"\s*,\s*"price"\s*:\s*"?([\d.,]+)',
        r'(?:product:price:amount|og:price:amount)"\s+content="([\d.,]+)"',
        r'itemprop="price"[^>]*content="([\d.,]+)"',
    ]
    for pat in fontes:
        for m in re.finditer(pat, html):
            f = _num(m.group(1))
            if f:
                return f
    m = re.search(r'(?:priceToPay|apexPriceToPay).*?a-price-whole">([\d.]+)</span>.*?a-price-fraction">(\d{2})',
                  html, re.S)
    if m:
        return _num(m.group(1).replace(".", "") + "." + m.group(2))
    return None


# Contexto SSL: usa os certificados do certifi quando o Python do sistema não acha os seus
# (acontece no macOS; no GitHub Actions o padrão já funciona)
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


def preco_ao_vivo(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=H),
                                   timeout=25, context=SSL_CTX)
        return preco_da_pagina(r.read().decode("utf-8", "ignore"))
    except Exception:
        return None


# ---------- Modo navegador (USAR_NAVEGADOR=1): roda no Mac com Chrome real ----------
# As lojas bloqueiam requisições de servidor (GitHub Actions lê 0 preço desde sempre).
# Com o Chrome do próprio computador a Amazon e parte das oficiais renderizam normalmente.

# Lojas que não adianta visitar nem com navegador (medido em 01/12/2026):
# - netshoes/nike: bloqueiam headless (página vazia/403)
# - amazon: página carrega mas o preço só existe após escolher tamanho (usar PA-API no futuro)
# - adidas: bloqueia headless após o redirect do tidd.ly
LOJAS_PULADAS_NAVEGADOR = ("netshoes",)
DOMINIOS_BLOQUEADOS = ("amazon.", "amzn.to", "nike.com", "adidas.com")


def precos_via_navegador(tarefas):
    """Busca os preços com Playwright + Chrome real. Retorna [(tarefa, preco|None)]."""
    from playwright.sync_api import sync_playwright
    resultados = []
    uteis = []
    for t in tarefas:
        if t[2] in LOJAS_PULADAS_NAVEGADOR or any(d in t[4] for d in DOMINIOS_BLOQUEADOS):
            resultados.append((t, None))
        else:
            uteis.append(t)
    print(f"  [navegador] visitando {len(uteis)} links (pulando {len(tarefas)-len(uteis)} de lojas bloqueadas)")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        pg = browser.new_page(locale="pt-BR")
        for t in uteis:
            url, preco = t[4], None
            try:
                pg.goto(url, wait_until="domcontentloaded", timeout=30000)
                # tidd.ly (Awin) redireciona via JS até a loja final — espera sair do wrapper
                if "tidd.ly" in url or "awin" in url:
                    try:
                        pg.wait_for_url(lambda u: "tidd.ly" not in u and "awin" not in u, timeout=15000)
                    except Exception:
                        pass
                pg.wait_for_timeout(2500)
                preco = preco_da_pagina(pg.content())
            except Exception as e:
                if os.environ.get("VERBOSO"):
                    print(f"  [navegador] ERRO {t[1]} ({t[2]}): {type(e).__name__} {str(e)[:90]}")
            if os.environ.get("VERBOSO"):
                print(f"  [navegador] {t[1]} ({t[2]}): {preco if preco else 'sem preço'}")
            resultados.append((t, preco))
        browser.close()
    return resultados


def fmt_preco(f):
    """1313.78 -> 'R$ 1313,78' (formato que o parse_price do sync entende)."""
    return ("R$ %.2f" % f).replace(".", ",")


def conectar():
    creds = Credentials.from_service_account_file(
        "credenciais.json",
        scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return gspread.authorize(creds).open_by_key(SHEET_ID).worksheet(ABA)


def enviar_email(mudancas, lidos, total):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    remet = os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br"
    if not key or not email:
        print("Sem secrets de e-mail — pulando envio.")
        return
    hoje = datetime.date.today().strftime("%d/%m")
    if mudancas:
        linhas = "".join(
            f"<tr><td style='padding:6px 10px;border-bottom:1px solid #eee'>{nome} <b>({loja})</b></td>"
            f"<td style='padding:6px 10px;border-bottom:1px solid #eee'>era R$ {antes:.2f}</td>"
            f"<td style='padding:6px 10px;border-bottom:1px solid #eee;color:#080'><b>agora R$ {agora:.2f}</b></td></tr>"
            for nome, loja, antes, agora in mudancas)
        html = (f"<p style='font-family:sans-serif'>🤖 Atualizei <b>{len(mudancas)} preço(s)</b> na planilha hoje "
                f"({hoje}), direto da página das lojas (li {lidos}/{total} links):</p>"
                f"<table style='font-family:sans-serif;font-size:14px;border-collapse:collapse'>{linhas}</table>"
                f"<p style='font-family:sans-serif;color:#666;font-size:13px'>O site atualiza na sincronização "
                f"das 8h (horário de Brasília). Lojas que bloqueiam robô ficam como estão.</p>")
        assunto = f"🤖 {len(mudancas)} preço(s) atualizado(s) na planilha — {hoje}"
    else:
        html = (f"<p style='font-family:sans-serif'>✅ Conferi {lidos}/{total} links hoje ({hoje}) "
                f"e os preços da planilha já estavam certos.</p>")
        assunto = f"✅ Preços conferidos, planilha em dia — {hoje}"
    body = {"sender": {"email": remet, "name": "Atualizador de Preços - Tênis Ideal"},
            "to": [{"email": email}], "subject": assunto, "htmlContent": html}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                 data=json.dumps(body).encode(),
                                 headers={"api-key": key, "Content-Type": "application/json",
                                          "accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as _:
        print(f"✅ E-mail enviado ({len(mudancas)} atualizações).")


def main():
    import time
    for tentativa in range(1, 6):
        try:
            ws = conectar()
            valores_teste = ws.row_values(1)
            break
        except Exception as e:
            print(f"  ⚠️ conexão com a planilha falhou (tentativa {tentativa}/5): {type(e).__name__}")
            if tentativa == 5:
                raise
            time.sleep(60 * tentativa)
    valores = ws.get_all_values()
    header = valores[0]
    col = {nome: i for i, nome in enumerate(header)}

    faltando = [c for par in LOJAS.values() for c in par if c not in col]
    if faltando:
        raise SystemExit(f"Colunas não encontradas na aba {ABA}: {faltando}")

    # Monta a lista de consultas: (linha_na_planilha, nome, loja, url, preco_atual)
    tarefas = []
    for i, row in enumerate(valores[1:], start=2):  # linha 1 = header; planilha é 1-indexada
        def cel(nome_col):
            idx = col[nome_col]
            return row[idx].strip() if idx < len(row) else ""
        if cel("ativo").lower() != "sim" or not cel("nome"):
            continue
        nome = f"{cel('marca')} {cel('nome')}".strip()
        for loja, (c_link, c_preco) in LOJAS.items():
            url = cel(c_link)
            if url and url != "-":
                tarefas.append((i, nome, loja, c_preco, url, _num(cel(c_preco))))

    limite = os.environ.get("LIMITE", "")
    if limite.isdigit():
        tarefas = tarefas[:int(limite)]
    print(f"🔎 Consultando {len(tarefas)} links de produto...")
    if os.environ.get("USAR_NAVEGADOR", "") == "1":
        resultados = precos_via_navegador(tarefas)
    else:
        resultados = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            futs = {ex.submit(preco_ao_vivo, t[4]): t for t in tarefas}
            for fut in concurrent.futures.as_completed(futs):
                resultados.append((futs[fut], fut.result()))

    lidos = sum(1 for _, p in resultados if p)
    mudancas, updates = [], []
    for (linha, nome, loja, c_preco, url, atual), vivo in resultados:
        if not vivo:
            continue
        if atual:
            ratio = vivo / atual
            if ratio < RATIO_LO or ratio > RATIO_HI:
                print(f"  ⚠️ descartado (implausível): {nome} ({loja}) R${atual:.2f} -> R${vivo:.2f}")
                continue
            if abs(vivo - atual) <= ABS_MIN:
                continue
        mudancas.append((nome, loja, atual or 0.0, vivo))
        updates.append(gspread.Cell(row=linha, col=col[c_preco] + 1, value=fmt_preco(vivo)))
        print(f"  💾 {nome} ({loja}): R${(atual or 0):.2f} -> R${vivo:.2f}")

    print(f"\nLinks lidos com preço: {lidos}/{len(tarefas)} | Atualizações: {len(mudancas)}")
    if updates and not DRY_RUN:
        # O Mac pode estar acordando do sono às 07:15 e a rede oscilar: tenta de novo
        # com conexão nova antes de desistir (em 03/12 o update se perdeu por timeout).
        import time
        for tentativa in range(1, 6):
            try:
                ws = conectar() if tentativa > 1 else ws
                ws.update_cells(updates, value_input_option="USER_ENTERED")
                print(f"✅ {len(updates)} célula(s) atualizadas na planilha.")
                break
            except Exception as e:
                print(f"  ⚠️ gravação falhou (tentativa {tentativa}/5): {type(e).__name__}")
                if tentativa == 5:
                    raise
                time.sleep(60 * tentativa)
    elif updates:
        print("(DRY_RUN=1 — nada foi escrito na planilha)")
    if not DRY_RUN:
        enviar_email(mudancas, lidos, len(tarefas))


if __name__ == "__main__":
    main()
