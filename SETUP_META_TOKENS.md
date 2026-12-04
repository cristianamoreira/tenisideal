# Setup dos tokens (Fase 2) — roteiro da sessão guiada

O Instagram usa a **API com login do Instagram**: o token vem do login direto
do @tenisideal_br e **não depende de Página do Facebook vinculada** (o vínculo
Página↔Instagram ficou bloqueado pela Meta em nov–dez/2026).

Pré-requisito: @tenisideal_br como conta **profissional** (já é) e **pública**
(a Meta exige conta pública para a API).

## 1. Criar o app (developers.facebook.com)
1. developers.facebook.com → Meus apps → Criar app
2. Caso de uso: **"Gerenciar mensagens e conteúdo no Instagram"**
   (ou "Instagram" / "Outro → Empresa", conforme a tela mostrar)
3. Nome: `Tenis Ideal Publisher` · seu e-mail → Criar
4. O app fica em **modo de desenvolvimento** — só as contas autorizadas por
   você conseguem usá-lo. Não precisa enviar para análise da Meta.

## 2. Gerar o token do Instagram (60 dias)
1. No painel do app: **Instagram → Configuração da API com login do Instagram**
2. Permissões necessárias: `instagram_business_basic` e
   `instagram_business_content_publish`
3. Em **"Gerar tokens de acesso"** → **Adicionar conta** → entrar com o
   @tenisideal_br na tela oficial do Instagram e autorizar
   - Se pedir: aceitar o convite de testador no app do Instagram em
     Configurações → Apps e sites → Convites de testador (se não aparecer no
     app, abrir instagram.com no navegador, mesmo caminho), e voltar ao painel
4. Clicar em **Gerar token** ao lado do @tenisideal_br → copiar → `TOKEN`
   (é o token de longa duração, 60 dias; não cole em chat nem em e-mail)

## 3. Descobrir o IG_USER_ID
    curl "https://graph.instagram.com/v24.0/me?fields=user_id,username&access_token=TOKEN"
Na resposta: `user_id` → é o **IG_USER_ID** (confira que `username` é tenisideal_br).

## 4. Token do GitHub para a renovação automática
O token do Instagram é renovado sozinho nos dias 1 e 15 de cada mês. Se o
Instagram devolver um token novo, o robô precisa de permissão para salvá-lo:
1. github.com → foto → Settings → Developer settings → Personal access tokens
   → **Fine-grained tokens** → Generate new token
2. Nome: `renovar-token-instagram` · Repository access: **Only select
   repositories → tenisideal** · Permissions → Repository → **Secrets: Read
   and write** (nada mais) · Expiration: a maior disponível (anote a data)
3. Copiar → `PAT`

## 5. Salvar os secrets
    gh secret set META_ACCESS_TOKEN -R cristianamoreira/tenisideal
    gh secret set IG_USER_ID -R cristianamoreira/tenisideal
    gh secret set GH_PAT_SECRETS -R cristianamoreira/tenisideal
(cada comando pede o valor: colar TOKEN, o user_id e o PAT, respectivamente)

## 6. Teste controlado
    gh workflow run conteudo-do-dia.yml -R cristianamoreira/tenisideal -f tipo=arte
Acompanhar: `gh run watch -R cristianamoreira/tenisideal` (ou aba Actions no
GitHub). Conferir: log do step "Publicar nas redes (dry-run até os tokens
existirem)" com o id do post + post no feed do @tenisideal_br.
A partir daí o rodízio diário publica sozinho.

No dia seguinte (o token precisa ter 24h para ser renovado), rodar uma vez:
    gh workflow run verificar-token-meta.yml -R cristianamoreira/tenisideal
e conferir no log "Token renovado, válido por mais 60 dias".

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

## Se algo der errado com o token do Instagram
- O renovador (verificar-token-meta.yml) manda e-mail se a renovação falhar
  ou se não conseguir salvar um token novo. Se a renovação falhar, há em geral
  ~30 dias de folga; se o aviso disser URGENTE (token novo não salvo), resolva
  no mesmo dia: refazer os passos 2 e 5 (5 min).
- Para cortar o acesso a qualquer momento: Instagram → Configurações → Apps
  e sites → remover `Tenis Ideal Publisher`.
- O PAT do GitHub expira na data anotada: gerar outro (passo 4) e atualizar
  o secret GH_PAT_SECRETS.
