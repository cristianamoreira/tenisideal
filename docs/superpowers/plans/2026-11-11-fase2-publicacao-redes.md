# Fase 2 — Publicação Automática (Instagram + TikTok) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publicar automaticamente o conteúdo diário no Instagram (feed/carrossel/Reel via Graph API) e TikTok (rascunho via Content API), com modo simulação completo para o código ficar pronto e testado ANTES dos tokens existirem.

**Architecture:** Clientes de API isolados (`meta_api.py`, `tiktok_api.py`) com transporte HTTP injetável (testável sem rede). Os geradores passam a gravar `saida_do_dia.json` (contrato via `saida_dia.py`). O orquestrador `publicar_redes.py` lê essa saída, monta as URLs públicas (mídia commitada no repo → tenisideal.com.br), espera o deploy e publica. Sem tokens → dry-run (loga o que faria, exit 0). Falha de publicação NUNCA derruba o workflow: vira ::warning + e-mail de alerta.

**Tech Stack:** Python 3 stdlib (urllib, json). Instagram Graph API v21.0. TikTok Content Posting API v2 (inbox/draft). pytest local. Git via python3 subprocess (bloqueio Xcode no Bash).

## Global Constraints

- **Fail-open na publicação:** `publicar_redes.py` SEMPRE sai com exit 0 (exceto erro de uso, exit 2). Falha de API → `::warning` + e-mail "poste manualmente" via Brevo. O e-mail diário dos geradores continua saindo ANTES da publicação (registro).
- **Dry-run:** sem `META_ACCESS_TOKEN`/`IG_USER_ID` (ou com `PUBLICAR_DRY_RUN=1`) → simula Instagram; sem `TIKTOK_*` → simula TikTok. Simulação loga exatamente as chamadas que faria.
- **Stdlib apenas** (urllib, json, time, os, sys). Nenhuma dependência nova.
- **Transporte injetável:** todo acesso HTTP dos clientes passa por `_http(...)` monkeypatchável. Testes NUNCA tocam a rede.
- **URLs públicas:** base `https://tenisideal.com.br/`. Mídia do banco já está pública em `banco_posts/<id>/...`; mídia gerada na hora é commitada em `posts/AAAA-MM-DD/` pelo workflow.
- pt-BR em texto, commits e comentários. Testes: `python3 -m pytest tests/ -v` (33 existentes + novos; nenhum pode quebrar). Git só via `python3 -c "import subprocess..."`.
- Spec de referência: `docs/superpowers/specs/2026-11-04-publicacao-automatica-redes-design.md` (seção Fase 2).

---

### Task 1: `meta_api.py` — cliente Instagram Graph API

**Files:**
- Create: `meta_api.py`
- Create: `tests/test_meta_api.py`

**Interfaces:**
- Produces (Task 3 consome):
  - `class MetaApiErro(Exception)`
  - `publicar_imagem(ig_user_id, token, url_imagem, legenda) -> str` (id do post)
  - `publicar_carrossel(ig_user_id, token, urls, legenda) -> str` — 2 a 10 URLs
  - `publicar_reel(ig_user_id, token, url_video, legenda) -> str`
  - `_http(url, params=None, metodo="POST") -> dict` — ÚNICO ponto de rede (monkeypatch nos testes)
- Constante `GRAPH = "https://graph.facebook.com/v21.0"`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -m pytest tests/test_meta_api.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meta_api'`

- [ ] **Step 3: Write the implementation**

```python
#!/usr/bin/env python3
"""Cliente mínimo da Instagram Graph API (Meta) para publicação de conteúdo.

Fluxo da API (v21.0): criar container de mídia -> aguardar processamento
(status_code FINISHED) -> media_publish. Carrossel: containers filhos
(is_carousel_item) -> container CAROUSEL com children -> publish.

Todo acesso de rede passa por _http() (único ponto, monkeypatchável).
As URLs de mídia precisam ser PÚBLICAS (a Meta baixa de lá).
"""
import json
import time
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/v21.0"
TENTATIVAS_STATUS = 30   # x 10s = até 5 min de processamento (Reels demoram)
INTERVALO_STATUS = 10


class MetaApiErro(Exception):
    pass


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
        corpo = e.read().decode("utf-8", "replace")[:400]
        raise MetaApiErro(f"HTTP {e.code}: {corpo}") from e
    except Exception as e:
        raise MetaApiErro(f"falha de rede: {e}") from e


def _criar_container(ig_user_id, token, params):
    params = dict(params, access_token=token)
    d = _http(f"{GRAPH}/{ig_user_id}/media", params)
    cid = d.get("id")
    if not cid:
        raise MetaApiErro(f"container sem id: {d}")
    return cid


def _aguardar(container_id, token):
    """Espera o container ficar FINISHED (Reels/imagens processam async)."""
    for _ in range(TENTATIVAS_STATUS):
        d = _http(f"{GRAPH}/{container_id}", {"fields": "status_code",
                                              "access_token": token}, metodo="GET")
        status = d.get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise MetaApiErro(f"container {container_id} com status {status}")
        time.sleep(INTERVALO_STATUS)
    raise MetaApiErro(f"container {container_id} não processou a tempo")


def _publicar(ig_user_id, token, container_id):
    d = _http(f"{GRAPH}/{ig_user_id}/media_publish",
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_meta_api.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'meta_api.py', 'tests/test_meta_api.py'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: meta_api — cliente Instagram Graph (imagem, carrossel, Reel) com transporte testável'], check=True)
"
```

---

### Task 2: `tiktok_api.py` — rascunho via Content Posting API

**Files:**
- Create: `tiktok_api.py`
- Create: `tests/test_tiktok_api.py`

**Interfaces:**
- Produces (Task 3 consome):
  - `class TikTokErro(Exception)`
  - `renovar_access_token(client_key, client_secret, refresh_token) -> dict` — `{"access_token", "refresh_token", ...}`
  - `enviar_rascunho(access_token, url_video, titulo) -> str` (publish_id) — modo inbox/draft: o vídeo aparece no app para a Cristiana confirmar
  - `_http(url, payload=None, headers=None, form=False) -> dict` — único ponto de rede

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_tiktok_api.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tiktok_api'`

- [ ] **Step 3: Write the implementation**

```python
#!/usr/bin/env python3
"""Cliente mínimo da TikTok Content Posting API (modo inbox/rascunho).

Sem auditoria da ByteDance, apps só podem enviar vídeo como RASCUNHO:
ele chega na caixa de entrada do app do TikTok e a dona confirma em 2 toques.
Fluxo: renovar access token (expira em 24h; o refresh dura ~1 ano) ->
inbox/video/init com PULL_FROM_URL (o TikTok baixa o vídeo da nossa URL).

Todo acesso de rede passa por _http() (monkeypatchável nos testes).
"""
import json
import urllib.parse
import urllib.request

BASE = "https://open.tiktokapis.com/v2"


class TikTokErro(Exception):
    pass


def _http(url, payload=None, headers=None, form=False):
    """POST JSON (ou form-urlencoded). Retorna o JSON da resposta."""
    if form:
        dados = urllib.parse.urlencode(payload or {}).encode()
        tipo = "application/x-www-form-urlencoded"
    else:
        dados = json.dumps(payload or {}).encode()
        tipo = "application/json; charset=utf-8"
    todas = {"Content-Type": tipo}
    todas.update(headers or {})
    req = urllib.request.Request(url, data=dados, headers=todas, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        corpo = e.read().decode("utf-8", "replace")[:400]
        raise TikTokErro(f"HTTP {e.code}: {corpo}") from e
    except Exception as e:
        raise TikTokErro(f"falha de rede: {e}") from e


def renovar_access_token(client_key, client_secret, refresh_token):
    """Access tokens do TikTok expiram em 24h — renovamos a cada execução."""
    d = _http(f"{BASE}/oauth/token/",
              {"client_key": client_key, "client_secret": client_secret,
               "grant_type": "refresh_token", "refresh_token": refresh_token},
              form=True)
    if not d.get("access_token"):
        raise TikTokErro(f"refresh falhou: {d}")
    return d


def enviar_rascunho(access_token, url_video, titulo):
    """Envia o vídeo como rascunho (inbox). Retorna o publish_id."""
    d = _http(f"{BASE}/post/publish/inbox/video/init/",
              {"source_info": {"source": "PULL_FROM_URL", "video_url": url_video},
               "post_info": {"title": titulo[:150]}},
              headers={"Authorization": f"Bearer {access_token}"})
    erro = (d.get("error") or {}).get("code", "ok")
    pid = (d.get("data") or {}).get("publish_id")
    if erro != "ok" or not pid:
        raise TikTokErro(f"init falhou: {d.get('error')}")
    return pid
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_tiktok_api.py -v`
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'tiktok_api.py', 'tests/test_tiktok_api.py'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: tiktok_api — rascunho via Content Posting API (inbox, PULL_FROM_URL)'], check=True)
"
```

---

### Task 3: `saida_dia.py` + geradores gravam a saída do dia

**Files:**
- Create: `saida_dia.py`
- Create: `tests/test_saida_dia.py`
- Modify: `gerar_arte_instagram.py` (função `main`, após obter png/legenda/assunto)
- Modify: `gerar_video_tiktok.py` (função `main`, idem)
- Modify: `gerar_carrossel_foto.py` (função `main`, após `copiar_para_raiz`)
- Modify: `gerar_carrossel_instagram.py` (função `main`, antes de `enviar_email`)
- Modify: `carrossel_do_banco.py` (função `consumir`, após envio)

**Interfaces:**
- Produces (Task 4 consome):
  - `escrever_saida(tipo, arquivos, legenda, assunto, caminho="saida_do_dia.json")` — tipo ∈ {"arte", "video", "carrossel", "carrossel_banco"}; arquivos são caminhos RELATIVOS à raiz do repo quando possível
  - `ler_saida(caminho="saida_do_dia.json") -> dict | None` — None se não existir
  - `mover_para_posts(data_str, caminho="saida_do_dia.json") -> list[str]` — copia os arquivos da saída para `posts/<data_str>/`, regrava a saída apontando para os novos caminhos e devolve-os (usada pelo workflow na Task 6; mídia do banco NÃO passa por aqui)
- Formato: `{"tipo": "...", "arquivos": ["..."], "legenda": "...", "assunto": "..."}`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_saida_dia.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `saida_dia.py`**

```python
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
```

- [ ] **Step 4: Integrar nos 5 produtores**

Em `gerar_arte_instagram.py`, no bloco de imports: `import saida_dia`. Na `main()`, após `enviar_email(png, legenda, assunto)` acrescentar:

```python
    saida_dia.escrever_saida("arte", [png], legenda, assunto)
```

Em `gerar_video_tiktok.py` (import + ao final da `main()`, após `enviar_email`):

```python
    saida_dia.escrever_saida("video", [mp4], legenda, tema["label"])
```

Em `gerar_carrossel_foto.py` (import + ao final da `main()`, após `enviar(...)` — usar os caminhos da raiz gerados por `copiar_para_raiz`):

```python
    saida_dia.escrever_saida("carrossel", copiados, legenda, assunto)
```

(Atenção: a `main()` atual desempacota `pngs, legenda, assunto = res` — `copiados` já existe.)

Em `gerar_carrossel_instagram.py` (import + ao final da `main()`, após `enviar_email(pngs, legenda, cfg["assunto"])`):

```python
    saida_dia.escrever_saida("carrossel", pngs, legenda, cfg["assunto"])
```

Em `carrossel_do_banco.py` (import no topo + dentro de `consumir()`, no bloco `if enviar_brevo(body):` logo após `salvar_fila`):

```python
        import saida_dia
        rel = [os.path.relpath(s, os.path.dirname(os.path.abspath(__file__)))
               for s in slides]
        saida_dia.escrever_saida("carrossel_banco", rel, legenda, assunto)
```

(Import local em `carrossel_do_banco.py` para não alterar o cabeçalho testado; os demais usam import de topo.)

- [ ] **Step 5: Run full suite**

Run: `python3 -m pytest tests/ -q && python3 -m py_compile saida_dia.py gerar_arte_instagram.py gerar_video_tiktok.py gerar_carrossel_foto.py gerar_carrossel_instagram.py carrossel_do_banco.py && echo OK`
Expected: 36 passed (33 + 3) e `OK`

- [ ] **Step 6: Commit**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'saida_dia.py', 'tests/test_saida_dia.py', 'gerar_arte_instagram.py',
                'gerar_video_tiktok.py', 'gerar_carrossel_foto.py', 'gerar_carrossel_instagram.py',
                'carrossel_do_banco.py'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: saida_do_dia.json — contrato entre geradores e publicador'], check=True)
"
```

---

### Task 4: `publicar_redes.py` — orquestrador com dry-run

**Files:**
- Create: `publicar_redes.py`
- Create: `tests/test_publicar_redes.py`

**Interfaces:**
- Consumes: `saida_dia.ler_saida()`; `meta_api.publicar_imagem/carrossel/reel` (Task 1); `tiktok_api.renovar_access_token/enviar_rascunho` (Task 2)
- Produces (Task 6 usa o CLI): `python3 publicar_redes.py` → exit 0 sempre (2 = sem saida_do_dia.json). Env: `META_ACCESS_TOKEN`, `IG_USER_ID`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN`, `PUBLICAR_DRY_RUN`, `BASE_URL` (default `https://tenisideal.com.br`), `BREVO_API_KEY`/`EMAIL_CUPONS` (alerta de falha)
- Funções testáveis:
  - `montar_urls(arquivos, base_url) -> list[str]` — normaliza caminho relativo → URL pública
  - `aguardar_urls(urls, tentativas=30, intervalo=10) -> bool` — poll HTTP 200 via `_url_ok(url)` (monkeypatchável)
  - `publicar(saida, cfg) -> dict` — `{"instagram": "post_id|SIMULADO|FALHOU:<msg>|None", "tiktok": ...}`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_publicar_redes.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the implementation**

```python
#!/usr/bin/env python3
"""Publica o conteúdo do dia nas redes (Instagram via Graph API; vídeo também
vai ao TikTok como rascunho). Roda como step do conteudo-do-dia.yml, DEPOIS
do e-mail diário (que continua sendo o registro).

FAIL-OPEN: este script NUNCA falha o workflow. Sem tokens -> simula (dry-run).
Falha de API -> loga ::warning, manda e-mail "poste manualmente" e sai 0.

Dry-run local: python3 publicar_redes.py  (sem secrets, com saida_do_dia.json)
"""
import os
import sys
import json
import time
import base64
import datetime
import urllib.request

import saida_dia
import meta_api
import tiktok_api

RAIZ = os.path.dirname(os.path.abspath(__file__))


def carregar_cfg():
    return dict(
        meta_token=os.environ.get("META_ACCESS_TOKEN", ""),
        ig_user_id=os.environ.get("IG_USER_ID", ""),
        tiktok_client_key=os.environ.get("TIKTOK_CLIENT_KEY", ""),
        tiktok_client_secret=os.environ.get("TIKTOK_CLIENT_SECRET", ""),
        tiktok_refresh_token=os.environ.get("TIKTOK_REFRESH_TOKEN", ""),
        base_url=os.environ.get("BASE_URL", "https://tenisideal.com.br"),
        dry_run=os.environ.get("PUBLICAR_DRY_RUN", "") == "1",
    )


def montar_urls(arquivos, base_url):
    urls = []
    for a in arquivos:
        rel = os.path.relpath(a, RAIZ) if os.path.isabs(a) else a
        rel = rel.lstrip("./")
        urls.append(f"{base_url}/{rel}")
    return urls


def _url_ok(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except Exception:
        return False


def aguardar_urls(urls, tentativas=30, intervalo=10):
    """Espera o deploy do site servir todas as URLs (Netlify ~1-2 min)."""
    for i in range(tentativas):
        pendentes = [u for u in urls if not _url_ok(u)]
        if not pendentes:
            return True
        print(f"  deploy... {len(pendentes)} URL(s) pendente(s) (tentativa {i+1}/{tentativas})")
        time.sleep(intervalo)
    return False


def _instagram(saida, urls, cfg):
    if cfg["dry_run"] or not (cfg["meta_token"] and cfg["ig_user_id"]):
        print(f"[SIMULADO] Instagram {saida['tipo']}: {len(urls)} mídia(s), "
              f"legenda {len(saida['legenda'])} chars")
        for u in urls:
            print(f"  [SIMULADO] mídia: {u}")
        return "SIMULADO"
    try:
        if saida["tipo"] == "video":
            return meta_api.publicar_reel(cfg["ig_user_id"], cfg["meta_token"],
                                          urls[0], saida["legenda"])
        if len(urls) == 1:
            return meta_api.publicar_imagem(cfg["ig_user_id"], cfg["meta_token"],
                                            urls[0], saida["legenda"])
        return meta_api.publicar_carrossel(cfg["ig_user_id"], cfg["meta_token"],
                                           urls, saida["legenda"])
    except meta_api.MetaApiErro as e:
        return f"FALHOU: {e}"


def _tiktok(saida, urls, cfg):
    if saida["tipo"] != "video":
        return None
    if cfg["dry_run"] or not (cfg["tiktok_client_key"] and cfg["tiktok_client_secret"]
                              and cfg["tiktok_refresh_token"]):
        print(f"[SIMULADO] TikTok rascunho: {urls[0]}")
        return "SIMULADO"
    try:
        tok = tiktok_api.renovar_access_token(cfg["tiktok_client_key"],
                                              cfg["tiktok_client_secret"],
                                              cfg["tiktok_refresh_token"])
        return tiktok_api.enviar_rascunho(tok["access_token"], urls[0],
                                          saida["assunto"])
    except tiktok_api.TikTokErro as e:
        return f"FALHOU: {e}"


def publicar(saida, cfg):
    urls = montar_urls(saida["arquivos"], cfg["base_url"])
    simulando = cfg["dry_run"] or not (cfg["meta_token"] and cfg["ig_user_id"])
    if not simulando and not aguardar_urls(urls):
        msg = "FALHOU: mídia não ficou pública a tempo (deploy do site)"
        return {"instagram": msg, "tiktok": msg if saida["tipo"] == "video" else None}
    return {"instagram": _instagram(saida, urls, cfg),
            "tiktok": _tiktok(saida, urls, cfg)}


def _alertar_falha(resultado, saida):
    """E-mail 'poste manualmente' via Brevo. Também fail-open."""
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    if not key or not email:
        return
    falhas = {k: v for k, v in resultado.items() if v and str(v).startswith("FALHOU")}
    if not falhas:
        return
    corpo = "".join(f"<li><b>{k}</b>: {v}</li>" for k, v in falhas.items())
    body = {"sender": {"email": os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br",
                       "name": "Publicador - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"⚠️ Publicação automática falhou — {saida['assunto']} — "
                       f"{datetime.date.today().strftime('%d/%m')}",
            "htmlContent": (f"<p>A publicação automática de hoje falhou. "
                            f"<b>Poste manualmente</b> usando o e-mail do conteúdo do dia.</p>"
                            f"<ul>{corpo}</ul>")}
    try:
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                     data=json.dumps(body).encode(),
                                     headers={"api-key": key,
                                              "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=30):
            print("e-mail de alerta de falha enviado")
    except Exception as e:
        print(f"[alerta de falha não enviado] {e}", file=sys.stderr)


def main():
    saida = saida_dia.ler_saida()
    if not saida:
        print("Sem saida_do_dia.json — nada a publicar (dia de folga ou gerador falhou).")
        sys.exit(2)
    cfg = carregar_cfg()
    r = publicar(saida, cfg)
    print(f"📣 Resultado: {json.dumps(r, ensure_ascii=False)}")
    teve_falha = any(v and str(v).startswith("FALHOU") for v in r.values())
    if teve_falha:
        print(f"::warning::Publicação com falha: {r} — e-mail de alerta enviado; poste manualmente.")
        _alertar_falha(r, saida)
    sys.exit(0)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests + dry-run real**

Run: `python3 -m pytest tests/test_publicar_redes.py -v` → 8 passed
Run também o dry-run de ponta a ponta (sem tokens, com uma saída de mentira):
```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import saida_dia
saida_dia.escrever_saida('carrossel_banco', ['banco_posts/2026-11-c01/slide-01.png',
    'banco_posts/2026-11-c01/slide-02.png'], 'legenda de teste', 'Teste')
" && python3 publicar_redes.py; echo "exit=$?"; rm -f saida_do_dia.json
```
Expected: linhas `[SIMULADO] Instagram carrossel_banco: 2 mídia(s)...` e `exit=0`

- [ ] **Step 5: Commit**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'publicar_redes.py', 'tests/test_publicar_redes.py'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: publicar_redes — orquestrador com dry-run e fail-open (Instagram + TikTok)'], check=True)
"
```

---

### Task 5: vigia mensal do token Meta

**Files:**
- Create: `verificar_token_meta.py`
- Create: `tests/test_verificar_token_meta.py`
- Create: `.github/workflows/verificar-token-meta.yml`

**Interfaces:**
- Consumes: `meta_api._http` (reuso do transporte, monkeypatch nos testes)
- Produces: `avaliar_token(info: dict) -> tuple[bool, str]` — (ok, mensagem); CLI: exit 0 sempre (fail-open), e-mail de alerta se inválido/expirando (<10 dias)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_verificar_token_meta.py
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import verificar_token_meta as vt


def test_token_valido_sem_expiracao():
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": 0})
    assert ok is True and "não expira" in msg


def test_token_valido_longe_de_expirar():
    daqui_30d = int(time.time()) + 30 * 86400
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": daqui_30d})
    assert ok is True


def test_token_expirando_alerta():
    daqui_3d = int(time.time()) + 3 * 86400
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": daqui_3d})
    assert ok is False and "expira" in msg.lower()


def test_token_invalido():
    ok, msg = vt.avaliar_token({"is_valid": False, "expires_at": 0})
    assert ok is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_verificar_token_meta.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the implementation**

```python
#!/usr/bin/env python3
"""Vigia mensal do token da Meta. Com token de Página de longa duração a
expiração não deve acontecer — este script é o alarme de incêndio caso a Meta
invalide o token (troca de senha, revisão de segurança etc.).

Checa via /debug_token e manda e-mail (Brevo) se inválido ou expirando em
menos de 10 dias. Fail-open: sai 0 sempre.
"""
import os
import sys
import json
import time
import datetime
import urllib.request

import meta_api

ALERTA_DIAS = 10


def avaliar_token(info):
    """info = campo 'data' do /debug_token. Retorna (ok, mensagem)."""
    if not info.get("is_valid"):
        return False, "Token INVÁLIDO — a publicação automática vai falhar."
    exp = info.get("expires_at") or 0
    if exp == 0:
        return True, "Token válido e não expira (token de Página de longa duração)."
    dias = (exp - time.time()) / 86400
    if dias < ALERTA_DIAS:
        return False, f"Token expira em {dias:.0f} dia(s) — renovar em SETUP_META_TOKENS.md."
    return True, f"Token válido, expira em {dias:.0f} dias."


def _alertar(msg):
    key = os.environ.get("BREVO_API_KEY", "")
    email = os.environ.get("EMAIL_CUPONS", "")
    if not key or not email:
        return
    body = {"sender": {"email": os.environ.get("EMAIL_REMETENTE") or "cupons@tenisideal.com.br",
                       "name": "Vigia de token - Tênis Ideal"},
            "to": [{"email": email}],
            "subject": f"🚨 Token da Meta precisa de atenção — {datetime.date.today().strftime('%d/%m')}",
            "htmlContent": f"<p>{msg}</p><p>Passo a passo de renovação: SETUP_META_TOKENS.md no repositório.</p>"}
    try:
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email",
                                     data=json.dumps(body).encode(),
                                     headers={"api-key": key, "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=30):
            print("alerta enviado")
    except Exception as e:
        print(f"[alerta não enviado] {e}", file=sys.stderr)


def main():
    token = os.environ.get("META_ACCESS_TOKEN", "")
    if not token:
        print("Sem META_ACCESS_TOKEN — vigia pulado (Fase 2 ainda não ligada).")
        sys.exit(0)
    try:
        d = meta_api._http(f"{meta_api.GRAPH}/debug_token",
                           {"input_token": token, "access_token": token}, metodo="GET")
        ok, msg = avaliar_token(d.get("data") or {})
        print(msg)
        if not ok:
            print(f"::warning::{msg}")
            _alertar(msg)
    except meta_api.MetaApiErro as e:
        print(f"::warning::debug_token falhou: {e}", file=sys.stderr)
        _alertar(f"Não consegui checar o token ({e}). Verifique manualmente.")
    sys.exit(0)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Workflow mensal `.github/workflows/verificar-token-meta.yml`**

```yaml
name: Vigia mensal do token da Meta

on:
  workflow_dispatch:
  schedule:
    - cron: '0 12 1 * *'   # dia 1 de cada mês, 09:00 BRT

permissions:
  contents: read

jobs:
  vigia:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - name: Checar o token
        env:
          META_ACCESS_TOKEN: ${{ secrets.META_ACCESS_TOKEN }}
          BREVO_API_KEY: ${{ secrets.BREVO_API_KEY }}
          EMAIL_CUPONS: ${{ secrets.EMAIL_CUPONS }}
          EMAIL_REMETENTE: ${{ secrets.EMAIL_REMETENTE }}
        run: python3 verificar_token_meta.py
```

- [ ] **Step 5: Run tests and commit**

Run: `python3 -m pytest tests/ -q` → **58 passed** (33 existentes + 6 meta_api + 4 tiktok_api + 3 saida_dia + 8 publicar_redes + 4 verificar_token) e `python3 verificar_token_meta.py` → "Sem META_ACCESS_TOKEN — vigia pulado" + exit 0.

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'verificar_token_meta.py', 'tests/test_verificar_token_meta.py',
                '.github/workflows/verificar-token-meta.yml'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: vigia mensal do token da Meta (debug_token + alerta por e-mail)'], check=True)
"
```

---

### Task 6: workflow — commit da mídia + step de publicação (dry-run já ativo)

**Files:**
- Modify: `.github/workflows/conteudo-do-dia.yml`

**Interfaces:**
- Consumes: `publicar_redes.py` (exit 0 sempre; 2 = sem saída) e `saida_do_dia.json` (Task 3)

- [ ] **Step 1: Novo step "Publicar a mídia do dia no site" (entre "Gerar e enviar o conteudo do dia" e "Commitar a fila do banco")**

```yaml
      - name: Publicar a mídia do dia no site (posts/)
        run: |
          # Mídia do banco já está pública em banco_posts/. Mídia gerada na hora
          # (carrossel_*.png, arte_*.png, video_tiktok.mp4) vai para posts/DATA/.
          if [ ! -f saida_do_dia.json ]; then
            echo "Sem saida_do_dia.json — nada a hospedar."
            exit 0
          fi
          TIPO=$(python3 -c "import saida_dia; print((saida_dia.ler_saida() or {}).get('tipo',''))")
          if [ "$TIPO" = "carrossel_banco" ]; then
            echo "Mídia do banco — já está pública no site."
            exit 0
          fi
          DATA=$(date -u +%F)
          python3 -c "import saida_dia; saida_dia.mover_para_posts('$DATA')"
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add "posts/$DATA"
          git commit -m "Mídia do dia para publicação ($DATA) (automático)"
          for i in 1 2 3; do
            git pull --rebase origin main && git push && break
            if [ "$i" = "3" ]; then
              echo "::warning::Push da mídia falhou — a publicação de hoje será simulada/falhará com aviso."
              exit 0
            fi
            sleep 15
          done

      - name: Publicar nas redes (dry-run até os tokens existirem)
        env:
          META_ACCESS_TOKEN: ${{ secrets.META_ACCESS_TOKEN }}
          IG_USER_ID: ${{ secrets.IG_USER_ID }}
          TIKTOK_CLIENT_KEY: ${{ secrets.TIKTOK_CLIENT_KEY }}
          TIKTOK_CLIENT_SECRET: ${{ secrets.TIKTOK_CLIENT_SECRET }}
          TIKTOK_REFRESH_TOKEN: ${{ secrets.TIKTOK_REFRESH_TOKEN }}
          BREVO_API_KEY: ${{ secrets.BREVO_API_KEY }}
          EMAIL_CUPONS: ${{ secrets.EMAIL_CUPONS }}
          EMAIL_REMETENTE: ${{ secrets.EMAIL_REMETENTE }}
        run: |
          if [ -f saida_do_dia.json ]; then
            python3 publicar_redes.py || true
          else
            echo "Sem saída do dia — nada a publicar."
          fi
```

Nota: secrets inexistentes viram string vazia → `publicar_redes.py` entra em modo SIMULADO sozinho. O `|| true` é cinto-e-suspensório do fail-open.

- [ ] **Step 2: Validar o YAML**

Run:
```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
txt = open('.github/workflows/conteudo-do-dia.yml').read()
assert '\t' not in txt, 'YAML com TAB!'
assert 'Publicar nas redes' in txt and 'saida_do_dia.json' in txt
print('YAML básico OK')"
```
(Com PyYAML disponível, validar também com `yaml.safe_load`.)

- [ ] **Step 3: Commit, push e e2e em dry-run**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', '.github/workflows/conteudo-do-dia.yml'], check=True)
subprocess.run(['git', 'commit', '-m', 'Feat: workflow — hospedagem da mídia e publicação nas redes (dry-run até os tokens)'], check=True)
subprocess.run(['git', 'pull', '--rebase', 'origin', 'main'], check=True)
subprocess.run(['git', 'push', 'origin', 'main'], check=True)
"
gh workflow run conteudo-do-dia.yml -R cristianamoreira/tenisideal -f tipo=arte
```
Aguardar o run e conferir no log: step "Publicar nas redes" mostra `[SIMULADO] Instagram arte: 1 mídia(s)...` e o job termina verde.

---

### Task 7: `SETUP_META_TOKENS.md` — roteiro do dia D + docs

**Files:**
- Create: `SETUP_META_TOKENS.md`
- Modify: `CLAUDE.md` (acrescentar 2 linhas na seção "Conteúdo diário e banco de posts")

- [ ] **Step 1: Escrever `SETUP_META_TOKENS.md`**

Conteúdo (completo, pronto para a sessão guiada de quinta):

```markdown
# Setup dos tokens da Meta (Fase 2) — roteiro da sessão guiada

Pré-requisito: Página "Tênis Ideal" VINCULADA ao @tenisideal_br
(business.facebook.com/settings → Contas → Contas do Instagram).

## 1. Criar o app (developers.facebook.com)
1. developers.facebook.com → Meus apps → Criar app
2. Caso de uso: "Outro" → Tipo: **Empresa/Business**
3. Nome: `Tenis Ideal Publisher` · e-mail da Cristiana → Criar

## 2. Token curto (Graph API Explorer)
1. developers.facebook.com/tools/explorer → selecionar o app
2. Permissões (Adicionar): `pages_show_list`, `pages_read_engagement`,
   `instagram_basic`, `instagram_content_publish`, `business_management`
3. "Generate Access Token" → autorizar com o Facebook da Cristiana,
   selecionando a Página Tênis Ideal e o @tenisideal_br
4. Copiar o token (curto, ~1h) → `TOKEN_CURTO`

## 3. Trocar por token longo (60 dias)
    curl "https://graph.facebook.com/v21.0/oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=TOKEN_CURTO"
(APP_ID/APP_SECRET: painel do app → Configurações → Básico.)
Resposta → `TOKEN_LONGO`.

## 4. Token de PÁGINA (não expira) + IG_USER_ID
    curl "https://graph.facebook.com/v21.0/me/accounts?fields=name,access_token,instagram_business_account&access_token=TOKEN_LONGO"
Na resposta, na Página "Tênis Ideal":
- `access_token` → é o **META_ACCESS_TOKEN** definitivo (Página, sem expiração)
- `instagram_business_account.id` → é o **IG_USER_ID**

## 5. Salvar os secrets
    gh secret set META_ACCESS_TOKEN -R cristianamoreira/tenisideal
    gh secret set IG_USER_ID -R cristianamoreira/tenisideal

## 6. Teste controlado
    gh workflow run conteudo-do-dia.yml -R cristianamoreira/tenisideal -f tipo=arte
Conferir: log do step "Publicar nas redes" com id do post + post no feed do
@tenisideal_br. A partir daí o rodízio diário publica sozinho.

## TikTok (depois)
1. developers.tiktok.com → registrar app → produto "Content Posting API"
2. Login Kit para obter refresh token do @tenisideal (escopo video.upload)
3. Secrets: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN
4. Sem auditoria: vídeo chega como RASCUNHO no app (confirmar em 2 toques)

## Se o token for invalidado algum dia
O vigia mensal (verificar-token-meta.yml) avisa por e-mail. Refazer os
passos 2-5 (15 min).
```

- [ ] **Step 2: CLAUDE.md — acrescentar ao parágrafo "Conteúdo diário e banco de posts"**

```markdown
Após gerar/enviar, o workflow hospeda a mídia em `posts/` (commit) e roda
`publicar_redes.py` (Instagram Graph + TikTok rascunho; SIMULADO até os
secrets `META_ACCESS_TOKEN`/`IG_USER_ID` existirem — ver SETUP_META_TOKENS.md).
```

- [ ] **Step 3: Commit e push**

```bash
cd "/Users/cristianamoreira/Desktop/Tenis Ideal" && python3 -c "
import subprocess
subprocess.run(['git', 'add', 'SETUP_META_TOKENS.md', 'CLAUDE.md'], check=True)
subprocess.run(['git', 'commit', '-m', 'Docs: roteiro de setup dos tokens Meta/TikTok + CLAUDE.md (fase 2)'], check=True)
subprocess.run(['git', 'pull', '--rebase', 'origin', 'main'], check=True)
subprocess.run(['git', 'push', 'origin', 'main'], check=True)
"
```

---

## Depois do plano

1. **Quinta (~48h):** tentativa única do vínculo Página↔Insta (business.facebook.com). Funcionou → sessão guiada do `SETUP_META_TOKENS.md` (~40 min) → publicação REAL ligada.
2. **TikTok:** registrar o app em paralelo (análise da ByteDance demora dias).
3. **Lauri Esportes:** advertiser ID → `config_afiliados.json` + produtos na planilha.
