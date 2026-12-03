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
Acompanhar: `gh run watch -R cristianamoreira/tenisideal` (ou aba Actions no
GitHub). Conferir: log do step "Publicar nas redes (dry-run até os tokens
existirem)" com o id do post + post no feed do @tenisideal_br.
A partir daí o rodízio diário publica sozinho.

## TikTok (depois)
1. developers.tiktok.com → registrar app → produto "Content Posting API"
2. **Verificar a URL property**: no portal do app, registrar e verificar o
   prefixo `https://www.tenisideal.com.br/` (com www — o domínio sem www
   redireciona e o PULL_FROM_URL do TikTok recusa URL não verificada)
3. Login Kit para obter refresh token do @tenisideal (escopo video.upload)
4. Secrets: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN
5. Sem auditoria: vídeo chega como RASCUNHO no app (confirmar em 2 toques)
6. Atenção ao refresh token: expira em ~365 dias e a ByteDance pode
   rotacioná-lo (a resposta da renovação traz um novo). Anotar a data do
   setup; se a publicação TikTok começar a falhar com erro de token,
   refazer o Login Kit e atualizar o secret TIKTOK_REFRESH_TOKEN

## Se o token for invalidado algum dia
O vigia mensal (verificar-token-meta.yml) avisa por e-mail. Refazer os
passos 2-5 (15 min).
