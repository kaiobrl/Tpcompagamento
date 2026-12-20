# Tapiocaria Expresso 🫓

Site de pedidos completo para uma tapiocaria: cardápio com fotos, carrinho lateral, checkout em uma página, **pagamento com Pix (Mercado Pago)** e **cartão de crédito (Stripe Checkout)**, acompanhamento do pedido em tempo real e painel administrativo protegido por senha.

- **Backend:** Python 3 + Flask + SQLite (sem ORM, sem Node no servidor)
- **Frontend:** HTML, CSS e JavaScript puros (sem frameworks, sem build)
- **Pagamentos:** Mercado Pago (Pix, principal) e Stripe (cartão, secundário)
- **Deploy:** pronto para Termux (celular Android) e Render

---

## 1. Estrutura de arquivos

```
tapiocaria/
├── app.py                  # Backend Flask completo (rotas, banco, pagamentos, webhooks, admin)
├── requirements.txt        # Dependências Python
├── .env.example            # Modelo das variáveis de ambiente (copie para .env)
├── .gitignore
├── Procfile                # Comando de start para plataformas PaaS
├── render.yaml             # Blueprint de deploy do Render
├── README.md               # Este arquivo
├── templates/
│   ├── base.html           # Layout base, fontes, CSS/JS, botão flutuante do WhatsApp
│   ├── index.html          # Home: hero, diferenciais, cardápio, como funciona, loja, carrinho
│   ├── checkout.html       # Checkout em uma página + modal do Pix
│   ├── sucesso.html        # Página de confirmação (aguardando pagamento / pago / cancelado)
│   ├── acompanhar.html     # Acompanhamento do pedido (linha do tempo)
│   ├── admin.html          # Login e painel administrativo
│   ├── erro.html           # Páginas de erro 404/405/500
│   ├── _footer.html        # Rodapé
│   └── _credits.html       # Créditos das fotos (licenças)
└── static/
    ├── style.css           # Estilos (mobile-first, paleta laranja/marrom/creme)
    ├── script.js           # Carrinho, checkout, Pix, polling, WhatsApp
    ├── favicon.svg         # Ícone e marca
    └── img/
        ├── carne-de-sol.jpg
        ├── queijo-coalho.jpg
        ├── chocolate-morango.jpg
        ├── queijo-geleia.jpg
        ├── banana.jpg
        ├── suco-laranja.jpg
        ├── cafe.jpg
        └── combo-casal.jpg
```

> O banco SQLite é criado automaticamente em `instance/tapiocaria.db` na primeira execução (ou no caminho definido em `DATABASE_PATH`).

---

## 2. Como rodar no Termux (Android)

```bash
pkg update && pkg upgrade -y
pkg install python -y

# Clone ou copie a pasta do projeto para o celular e entre nela
cd ~/tapiocaria

python -m pip install --upgrade pip
pip install -r requirements.txt

# Configure as variáveis de ambiente
cp .env.example .env
nano .env      # preencha pelo menos SECRET_KEY, ADMIN_PASSWORD e, se tiver, os tokens
```

Conteúdo mínimo do `.env` para rodar localmente:

```env
SECRET_KEY=cole-uma-chave-aleatoria-grande
PUBLIC_BASE_URL=http://127.0.0.1:5000
ADMIN_PASSWORD=uma-senha-forte
MP_ACCESS_TOKEN=SEU_TOKEN_MERCADO_PAGO
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
```

Gere uma `SECRET_KEY` com:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Inicie o servidor:

```bash
python app.py
```

Acesse no navegador do celular: **http://127.0.0.1:5000**
Painel da loja: **http://127.0.0.1:5000/admin**

> No Termux, o `app.run` usa o servidor de desenvolvimento do Flask — suficiente para testar. Para produção use Gunicorn (Linux/Render) ou mantenha o aparelho apenas para testes.
> Enquanto não houver `MP_ACCESS_TOKEN` / `STRIPE_SECRET_KEY`, o site funciona normalmente, mas os botões de pagamento correspondentes ficam desabilitados com um aviso no checkout.

---

## 3. Como rodar em um computador (Linux/macOS/Windows)

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # edite o .env
python app.py
```

Produção local com Gunicorn:

```bash
gunicorn app:app --bind 0.0.0.0:5000 --workers 2 --threads 4 --timeout 60
```

---

## 4. Variáveis de ambiente

| Variável | Obrigatória? | Descrição |
|---|---|---|
| `SECRET_KEY` | recomendada | Assina o cookie de sessão do admin. Sem ela, o app gera uma chave aleatória a cada reinício. |
| `PUBLIC_BASE_URL` | recomendada | URL pública do site (ex.: `https://seu-app.onrender.com`). Usada nos links de retorno do Stripe e nas URLs de webhook. Sem barra no final. |
| `ADMIN_PASSWORD` | sim (para o admin) | Senha do painel `/admin`. Sem ela, o login fica bloqueado. |
| `DATABASE_PATH` | opcional | Caminho do arquivo SQLite. Padrão: `instance/tapiocaria.db`. No Render com disco: `/var/data/tapiocaria.db`. |
| `MP_ACCESS_TOKEN` | para Pix | Access Token do Mercado Pago (use o de **teste** durante os testes). |
| `MP_WEBHOOK_SECRET` | recomendada | "Assinatura secreta" do webhook do Mercado Pago. Se preenchida, o header `x-signature` é validado. |
| `STRIPE_SECRET_KEY` | para cartão | Chave secreta da Stripe (`sk_test_...` ou `sk_live_...`). |
| `STRIPE_WEBHOOK_SECRET` | sim (para cartão) | Segredo do endpoint de webhook (`whsec_...`). Obrigatório para validar as notificações da Stripe. |
| `STORE_WHATSAPP` | opcional | WhatsApp da loja no formato `55` + DDD + número. Padrão: `5511991234567`. |
| `STORE_ADDRESS` | opcional | Endereço exibido no site. |
| `STORE_HOURS` | opcional | Horário de funcionamento exibido no site. |
| `PIX_EXPIRATION_MINUTES` | opcional | Validade do Pix em minutos (padrão `15`, entre 5 e 60). |
| `TRUST_PROXY` | opcional | `1` (padrão) quando atrás de proxy reverso (Render); `0` para desligar o ProxyFix. |
| `PORT` | opcional | Porta HTTP (padrão `5000`; o Render define automaticamente). |

> ⚠️ **Nunca** coloque tokens ou senhas em arquivos versionados. O `.env` está no `.gitignore`.

---

## 5. Configurando o Mercado Pago (Pix)

1. Crie uma aplicação em <https://www.mercadopago.com.br/developers/panel/app>.
2. Copie o **Access Token** (de preferência o de **teste**, em *Credenciais de teste*) para `MP_ACCESS_TOKEN`.
3. Publique o site (ou exponha sua máquina com um túnel HTTPS, ex.: `cloudflared tunnel --url http://127.0.0.1:5000` ou `ngrok http 5000`) e defina `PUBLIC_BASE_URL` com essa URL pública.
4. No painel do Mercado Pago, em **Webhooks / Notificações**, cadastre a URL:
   ```
   https://SEU-DOMINIO/webhook/mercadopago
   ```
   Marque os eventos de **Pagamentos** (`payment`). Copie a **assinatura secreta** para `MP_WEBHOOK_SECRET` (opcional, mas recomendado).
5. O fluxo implementado:
   - O site cria o pagamento Pix via `POST /v1/payments` com `external_reference` = código público do pedido e `notification_url` apontando para o webhook.
   - O QR Code (base64) e o código **copia e cola** aparecem no modal, com contagem regressiva de 15 minutos.
   - O frontend consulta `GET /api/orders/<codigo>/status` a cada 3 segundos; quando o webhook confirma, a página redireciona para a confirmação automaticamente.
   - Se o Pix expirar, o botão **Gerar novo Pix** chama `POST /api/orders/<codigo>/pix` e cria um novo QR para o mesmo pedido.
   - O webhook **sempre** consulta o pagamento na API do Mercado Pago antes de confiar no aviso, valida a assinatura (quando configurada), confere se o valor pago é suficiente e aí sim marca o pedido como **PAGO**.

### Testando Pix sem dinheiro real

- Use as **credenciais de teste** e um **usuário de teste comprador** no Mercado Pago (Painel do desenvolvedor → *Contas de teste*). Faça login no app/site do Mercado Pago com esse usuário para simular um pagamento Pix aprovado.
- Alternativa simples para homologar o restante do fluxo: crie um pedido pelo site, pague um Pix real de valor baixo (ex.: R$ 0,01 configurando os preços em `MENU`), e confirme que o pedido muda para **PAGO** no painel `/admin`.
- Em produção, a URL do webhook precisa ser **HTTPS pública**. Em desenvolvimento local, use um túnel.

---

## 6. Configurando a Stripe (Cartão de crédito)

1. Crie uma conta em <https://dashboard.stripe.com> e ative o modo de teste.
2. Em **Desenvolvedores → Chaves de API**, copie a **Chave secreta** (`sk_test_...`) para `STRIPE_SECRET_KEY`.
3. Em **Desenvolvedores → Webhooks → Adicionar endpoint**:
   - URL do endpoint: `https://SEU-DOMINIO/webhook/stripe`
   - Eventos: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`, `payment_intent.succeeded`
   - Copie o **Signing secret** (`whsec_...`) para `STRIPE_WEBHOOK_SECRET`.
4. O fluxo implementado:
   - O pedido é salvo como **PENDENTE** e uma **Checkout Session** é criada com valores em **centavos** e moeda `brl` (incluindo a taxa de entrega como item separado, quando houver).
   - O cliente é redirecionado para a página segura da Stripe.
   - Em caso de sucesso, volta para `/sucesso?pedido=CODIGO`; em caso de cancelamento, volta para `/checkout?cancelado=1` com o carrinho preservado.
   - O webhook `/webhook/stripe` valida a assinatura (`Stripe-Signature`), confere `payment_status == "paid"` e o valor total, e marca o pedido como **PAGO**.

### Cartões de teste da Stripe

| Cartão | Resultado |
|---|---|
| `4242 4242 4242 4242` | Pagamento aprovado |
| `4000 0025 0000 3155` | Exige autenticação 3D Secure |
| `4000 0000 0000 9995` | Recusado por falta de limite |

Use qualquer validade futura, qualquer CVC (ex.: `123`) e qualquer CEP. Em modo de teste, não use dados reais.

### Testar webhooks localmente (opcional)

```bash
stripe listen --forward-to http://127.0.0.1:5000/webhook/stripe
# copie o whsec_... exibido para STRIPE_WEBHOOK_SECRET no .env e reinicie o app
```

---

## 7. Deploy no Render

1. Envie o projeto para um repositório no GitHub (o `.env` **não** será enviado).
2. No Render, clique em **New → Blueprint**, selecione o repositório e aplique o `render.yaml` (ou crie um **Web Service** manualmente):
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60`
   - **Health Check Path:** `/healthz`
3. Em **Environment / Environment Variables**, preencha:
   - `PUBLIC_BASE_URL` = `https://SEU-APP.onrender.com`
   - `ADMIN_PASSWORD` = senha forte do painel
   - `STORE_WHATSAPP`, `STORE_ADDRESS`, `STORE_HOURS`
   - `MP_ACCESS_TOKEN`, `MP_WEBHOOK_SECRET`
   - `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`
   - `SECRET_KEY` (o Blueprint gera automaticamente com `generateValue: true`; em serviço manual, gere e cole).
4. **Banco de dados persistente (importante):** o disco do Render é efêmero. No plano gratuito, o SQLite é recriado a cada deploy/reinício (some o histórico de pedidos). Para manter os pedidos:
   - adicione um **Persistent Disk** montado em `/var/data`;
   - defina `DATABASE_PATH=/var/data/tapiocaria.db`;
   - no `render.yaml`, descomente as duas linhas de `DATABASE_PATH` e acrescente o bloco de disco:
     ```yaml
     disk:
       name: tapiocaria-data
       mountPath: /var/data
       sizeGB: 1
     ```
   - Em plano pago com disco, use 1 worker do Gunicorn (`--workers 1`) ou migre para um banco gerenciado (Postgres) se precisar de mais escala; o SQLite com 2 workers atende bem uma loja pequena.
5. Depois do deploy, cadastre as URLs de webhook nos painéis do Mercado Pago e da Stripe com o domínio do Render.

> No Render, o `PUBLIC_BASE_URL` precisa ser exatamente o domínio HTTPS gerado — os webhooks dependem disso.

---

## 8. Painel administrativo (`/admin`)

- Acesse `/admin` e entre com a senha definida em `ADMIN_PASSWORD`.
- Abas: **Pagos e em andamento**, **Aguardando pagamento**, **Cancelados**, **Todos**.
- Cartões de resumo: faturamento de hoje (horário de São Paulo), pedidos em andamento e pedidos aguardando pagamento.
- Em cada pedido você vê: cliente com link direto para o WhatsApp, endereço/bairro/taxa, itens, total, IDs de pagamento e o seletor de status.
- **Regra importante:** um pedido **PENDENTE** nunca pode ser marcado como **PAGO** pelo painel — isso só acontece pelo webhook do provedor. Para pedidos pendentes, o admin só pode **cancelar**.
- Para pedidos pagos, o admin pode aplicar: **Pagamento confirmado**, **Preparando**, **Saiu para entrega** ou **Entregue** (na retirada, “Pronto para retirada”) e **Cancelado**. A página de acompanhamento do cliente mostra a linha do tempo e se atualiza sozinha.

---

## 9. Roteiro de testes manuais

1. **Home:** abra `/`, confira as fotos, filtre por categoria (Todos, Salgadas, Doces, Bebidas, Combos), adicione itens ao carrinho e teste `+`/`−`/remover no drawer e nos cartões. Recarregue a página: o carrinho persiste (`localStorage`).
2. **Checkout vazio:** acesse `/checkout` sem itens → aparece o estado “Seu carrinho está vazio”.
3. **Validação:** tente pagar sem preencher nome/WhatsApp/bairro/endereço; veja as mensagens de erro. Teste “Retirar no local” (endereço some, taxa vira Grátis). Troque o bairro e veja a taxa e o total mudarem.
4. **Pix:** clique em **Pagar com Pix** → modal com QR Code, código copia e cola (botão “Copiar código”), temporizador de 15 minutos e status “Aguardando…”. Pague com Pix de teste/real. Ao confirmar, a tela redireciona para a página de sucesso.
5. **Expiração do Pix:** o app aceita de 5 a 60 minutos em `PIX_EXPIRATION_MINUTES` (padrão 15). Para testar a expiração sem esperar, reduza temporariamente o limite `max(5, ...)` em `pix_expiration_minutes()` (no `app.py`) e use `PIX_EXPIRATION_MINUTES=1`. Ao expirar, o modal rola até o aviso e aparece **Gerar novo Pix**, que cria um novo QR para o mesmo pedido (sem duplicar o pedido no banco).
6. **Cartão:** com a Stripe em modo de teste, clique em **Pagar com Cartão**, use `4242 4242 4242 4242` com validade futura e CVC `123`. Deve redirecionar para `/sucesso?pedido=...` e atualizar para **Pedido confirmado** quando o webhook chegar. Teste também o botão de cancelar na Stripe e confirme o aviso em `/checkout?cancelado=1`.
7. **Acompanhamento:** abra `/pedido/<codigo>`; no `/admin`, mude o status para “Preparando” e “Saiu para entrega” e veja a linha do tempo mudar e a página se atualizar sozinha.
8. **WhatsApp:** os botões do WhatsApp abrem o `wa.me` com o resumo do carrinho (ou do pedido, nas páginas de status).
9. **Admin:** tente senha errada (mensagem de erro), faça login, teste filtros, tente marcar um pedido pendente como PAGO (deve ser bloqueado), faça logout.
10. **Segurança:** confirme que nenhum token aparece no HTML/JS entregue ao navegador; em produção use HTTPS e senhas fortes.

---

## 10. Rotas da API e endpoints

| Método | Rota | Descrição |
|---|---|---|
| GET | `/` | Home com cardápio |
| GET | `/checkout` | Página de checkout |
| POST | `/api/orders` | Cria pedido (`PENDENTE`) e inicia Pix ou Stripe. Corpo JSON: `{name, phone, email?, address, neighborhood, payment_method: "pix"\|"card", items: [{id, qty}]}` |
| POST | `/api/orders/<codigo>/pix` | Gera novo QR Pix para pedido pendente |
| GET | `/api/orders/<codigo>/status` | Status público do pedido (usado no polling) |
| GET | `/sucesso?pedido=<codigo>` | Confirmação do pedido |
| GET | `/pedido/<codigo>` | Acompanhamento do pedido |
| GET/POST | `/webhook/mercadopago` | Webhook do Mercado Pago |
| POST | `/webhook/stripe` | Webhook da Stripe (valida assinatura) |
| GET | `/healthz` | Health check |
| GET | `/admin` | Login / painel administrativo |
| POST | `/admin/login`, `/admin/logout`, `/admin/pedidos/<id>/status` | Ações do painel (com CSRF) |

Preços, taxas e totais são sempre **recalculados no servidor** a partir do cardápio; o navegador nunca define valores.

---

## 11. Personalização rápida

- **Cardápio e preços:** edite a lista `MENU` no início de `app.py` (valores em centavos, ex.: `2490` = R$ 24,90). As imagens ficam em `static/img/` e são referenciadas no campo `"image"`.
- **Taxas de entrega:** dicionário `DELIVERY_FEES` em `app.py` (chave = nome do bairro, valor em centavos; `"Retirar no local": 0`).
- **Cores e fontes:** variáveis no topo de `static/style.css` (`--orange`, `--brown`, `--cream`, `--font-display`, `--font-body`).
- **Dados da loja:** variáveis `STORE_WHATSAPP`, `STORE_ADDRESS`, `STORE_HOURS` no `.env` (ou padrões em `store_info()`).

---

## 12. Segurança

- Nenhum segredo é enviado ao navegador: tokens ficam apenas no servidor (`.env`).
- Webhook Stripe valida a assinatura com `STRIPE_WEBHOOK_SECRET`; webhook Mercado Pago valida `x-signature` quando `MP_WEBHOOK_SECRET` está definido e sempre confere o pagamento na API antes de marcar como pago.
- Um pedido só muda para `PAGO` pelos webhooks; o admin não consegue definir `PAGO` manualmente para pedidos pendentes.
- Painel admin protegido por senha (`ADMIN_PASSWORD`), tokens CSRF em formulários, rate limit de login e cookie de sessão `HttpOnly` + `SameSite=Lax` (e `Secure` quando `PUBLIC_BASE_URL` é HTTPS).
- Headers de segurança (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy) são aplicados em `after_request`.
- Em produção, use senhas fortes, HTTPS e mantenha as dependências atualizadas.

---

## 13. Créditos das fotos

As fotos do cardápio vêm do Wikimedia Commons e do Unsplash; os créditos completos e links das licenças aparecem no rodapé do site (componente “Créditos das fotos do cardápio”) e no arquivo `templates/_credits.html`.

- “Tapioca do Alto da Sé – Olinda-PE”, Anizio (Olinda) da Silva — CC BY-SA 2.0
- “Tapioca 01”, Prateek Pattanaik — CC BY-SA 4.0
- “Tapioca com nutella”, Priscila Diniz — CC BY 2.0
- “Tapioca com queijo coalho 9354 orig”, Silvagc — CC BY-SA 4.0
- “Tapioca and coconut”, Judethedeus — CC0 1.0
- Fotos de suco de laranja e café: Unsplash (`photo-1613478223719-2ab802602423` e `photo-1514432324607-a09d9b4aefdd`)

---

## 14. Problemas comuns

| Sintoma | Causa provável / solução |
|---|---|
| “Pagamento Pix indisponível: configure `MP_ACCESS_TOKEN`” | Falta a variável no `.env`/Render. Preencha e reinicie. |
| “Pagamento com cartão indisponível: configure `STRIPE_SECRET_KEY`” | Falta a chave secreta da Stripe. |
| Pix gerado, mas pedido não muda para PAGO | Webhook não está chegando. Confira `PUBLIC_BASE_URL` (HTTPS público), a URL cadastrada no Mercado Pago e a `MP_WEBHOOK_SECRET`. |
| Stripe retorna 400 no webhook | `STRIPE_WEBHOOK_SECRET` incorreto ou endpoint apontando para outro segredo. |
| Pedidos somem no Render | Falta Persistent Disk + `DATABASE_PATH=/var/data/tapiocaria.db`. |
| Login do admin não funciona | `ADMIN_PASSWORD` não definida (ou diferente após o deploy). |
# Tpcompagamento
