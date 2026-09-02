# Microgeração Solar

Dashboard para upload, armazenamento e visualização dos relatórios de microgeração da **Neoenergia Pernambuco** (planta Veronica Barbosa Ximenes da Luz).

## Funcionalidades

- Upload automático de vários PDFs de uma vez (Relatório Resumo de Microgeração)
- Extração de consumo por cliente, geração da planta, compensação e **saldo de crédito acumulado** (seção *Resumo do saldo de crédito por unidade*)
- Banco SQLite persistente em volume Docker (`/data`)
- Dashboard com gráficos, ranking, tendência de geração e relatório imprimível (PDF via navegador)
- Exportação CSV dos dados brutos
- Login opcional (senha do dia ou desligado)
- Export/import de dados (JSON e `.db`) para migração entre ambientes

## Pré-requisitos

- [Docker](https://www.docker.com/) e Docker Compose
- Porta `8501` disponível
- PDFs do **Relatório Resumo de Microgeração** da Neoenergia Pernambuco

---

## Início rápido (local)

```bash
cd microgeracao
docker compose up -d --build
```

Acesse: **http://localhost:8501**

Por padrão o app abre **sem senha** (`MICROGERACAO_REQUIRE_AUTH=false` no `docker-compose.yml`).

---

## Passo a passo — primeiro uso ou reimportar tudo

Use este fluxo quando for carregar o histórico completo de relatórios.

### 1. Limpar o banco (opcional)

Em **Carregar relatório** (ou **Administração → Zona de perigo**):

1. Digite a **senha de administrador** (`ADMIN_PASSWORD` configurada no servidor)
2. Clique em **“Limpar todos os dados”** / **“Apagar tudo”**

Isso apaga consumo, geração e histórico de uploads. O volume Docker (`/data`) continua existindo, só os registros são removidos.

### 2. Enviar os PDFs

Na mesma página:

1. Clique em **“Selecione os arquivos PDF”**
2. Escolha **todos** os relatórios de uma vez (Ctrl/Cmd + clique)
3. Aguarde — o app importa **automaticamente**, sem botão “Salvar” em cada arquivo

Ao terminar, aparece uma tabela com o resultado de cada arquivo:

| Status | Significado |
|--------|-------------|
| **importado** | Período novo gravado no banco |
| **duplicado — ignorado** | Esse período já existia; nada foi alterado |
| **erro** | PDF ilegível ou período não identificado |

### 3. Conferir o Dashboard

Em **Dashboard** você vê:

- Consumo histórico por cliente
- Ranking e tabela do último mês (com **crédito acum.** da seção do resumo do PDF)
- Geração, sazonalidade, comparativo anual e linha de tendência

### 4. Imprimir ou enviar relatório (PDF)

No Dashboard: **Ctrl+P** (Windows/Linux) ou **Cmd+P** (Mac) → **Salvar como PDF**.

- Ative **Gráficos de fundo** se algum gráfico sair em branco
- Desative cabeçalho e rodapé do navegador

---

## Uso das páginas

### Carregar relatório

- Importação em lote automática
- Duplicatas de período são ignoradas
- Botão para limpar todo o banco antes de reimportar
- **“Processar outro lote”** — limpa a lista da tela para enviar novos arquivos sem misturar com o lote anterior

### Dashboard

Relatório visual para análise e impressão. O ranking usa o período escolhido no seletor (padrão: último mês).

### Dados brutos

Tabelas completas de consumo e geração, com exportação CSV.

### Administração

| Aba | Função |
|-----|--------|
| **Migração de dados** | Exportar/importar JSON ou `.db` |
| **Segurança** | Status do login e senha do dia (se ativado) |
| **Zona de perigo** | Apagar tudo (exige `ADMIN_PASSWORD`) |

---

## Variáveis de ambiente

Configure no **Easypanel → Environment** (ou no `docker-compose.yml` local).

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `MICROGERACAO_REQUIRE_AUTH` | `false` | `false` = app aberto; `true` = exige senha na entrada |
| `ADMIN_PASSWORD` | *(vazio)* | Senha obrigatória para **apagar todos os dados** |
| `MICROGERACAO_MASTER_KEY` | *(vazio)* | Senha fixa; se definida, substitui a senha do dia |
| `TZ` | `America/Recife` | Fuso para senha do dia e datas |

### Exemplo — rede familiar (sem login)

```env
TZ=America/Recife
MICROGERACAO_REQUIRE_AUTH=false
ADMIN_PASSWORD=uma-senha-forte-para-apagar-dados
```

Sem `ADMIN_PASSWORD`, os botões de limpar banco ficam desabilitados (com aviso na tela).

### Exemplo — com senha do dia

```env
TZ=America/Recife
MICROGERACAO_REQUIRE_AUTH=true
```

### Exemplo — senha fixa (sem mudar todo dia)

```env
TZ=America/Recife
MICROGERACAO_REQUIRE_AUTH=true
MICROGERACAO_MASTER_KEY=MinhaSenhaSecreta123
```

Reinicie o container após alterar variáveis.

---

## Login (quando `REQUIRE_AUTH=true`)

A tela de entrada **não mostra** a regra da senha (fica só neste README para você compartilhar).

A senha **muda à meia-noite** (fuso `TZ` do servidor).

**Fórmula:** `vera` + **DDMMAA** (dia + mês + ano, 2 dígitos cada, sem barras)

| Data | DDMMAA | Senha |
|------|--------|-------|
| 25/05/2026 | `250526` | `vera250526` |
| 01/12/2026 | `011226` | `vera011226` |

Passo a passo:

1. Data de hoje: 25/05/2026  
2. Dia `25`, mês `05`, ano `26` → `250526`  
3. Senha: `vera250526`  

Maiúsculas/minúsculas não importam.

Após entrar, o navegador pode lembrar a sessão até 23:59 (se login estiver ativo). Use **Sair** na barra lateral para deslogar.

---

## Deploy no Easypanel

Repositório: [github.com/andreximenes/microgeracao-solar](https://github.com/andreximenes/microgeracao-solar)

1. Crie um app **App → Git** apontando para o repositório acima, branch `main`.
2. **Build:** Dockerfile na raiz (não precisa comando de start extra — o `ENTRYPOINT` já sobe o Streamlit).
3. **Porta HTTP do app:** `8501` (deve ser a mesma que o container escuta).
4. **Start command:** deixe **vazio** (use o ENTRYPOINT da imagem). Se preencher algo no painel, sobrescreve o Dockerfile e o serviço pode não subir.
5. **Volume persistente:** monte em `/data`  
   - Banco: `/data/microgeracao.db`  
   - Sessões de login: `/data/sessions/`  
6. **Environment** — exemplo mínimo:

```env
TZ=America/Recife
MICROGERACAO_REQUIRE_AUTH=false
ADMIN_PASSWORD=sua-senha-admin
PORT=8501
```

7. Redeploy. Nos logs deve aparecer algo como `You can now view your Streamlit app in your browser`.

### Serviço não inicia no Easypanel

| Verificação | Valor correto |
|-------------|----------------|
| Porta exposta no painel | `8501` |
| `PORT` (env) | `8501` (ou omita — padrão da imagem) |
| Start command | vazio |
| Logs do container | sem `curl: not found` (healthcheck antigo removido) |

O Dockerfile **não precisa** de serviço tipo systemd: o processo principal do container **é** o `streamlit run` (via `docker-entrypoint.sh`).

### Migrar dados do computador local para o Easypanel

1. **No local:** Administração → Migração → **Exportar JSON**
2. **No Easypanel:** suba o app com volume em `/data`
3. **No Easypanel:** Administração → **Importar JSON** → modo *Mesclar* ou *Substituir tudo*

Formato JSON:

```json
{
  "version": 1,
  "exported_at": "...",
  "consumo": [...],
  "geracao": [...],
  "uploads": [...]
}
```

Alternativa: **Exportar / Importar banco (.db)** — cópia integral do SQLite (importação substitui tudo e gera backup `.db.bak`).

---

## Comandos úteis

```bash
# Subir / atualizar após mudança no código
docker compose up -d --build

# Parar (dados ficam no volume)
docker compose down

# Ver logs
docker compose logs -f

# Backup manual do banco
docker cp microgeracao-solar:/data/microgeracao.db ./backup_$(date +%Y%m%d).db

# Restaurar backup no container
docker cp ./backup_20260525.db microgeracao-solar:/data/microgeracao.db
docker compose restart
```

---

## Rede local

Descubra o IP da máquina e acesse `http://SEU_IP:8501`. Libere a porta **8501** no firewall se necessário.

```bash
# macOS / Linux
ipconfig getifaddr en0
# ou
hostname -I
```

---

## Clientes cadastrados

| Nome | Código |
|------|--------|
| Vera | 7046869235 |
| Paulinho | 7046933162 |
| André | 7052902252 |
| Marize | 7052902090 |

Para incluir outro cliente, edite o dicionário `CLIENTS` em `app/app.py` e faça rebuild.

---

## Estrutura do projeto

```
microgeracao/
├── app/
│   ├── app.py              # aplicação Streamlit
│   └── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

---

## Problemas comuns

| Problema | O que fazer |
|----------|-------------|
| Pede senha toda hora | Defina `MICROGERACAO_REQUIRE_AUTH=false` ou use login só em rede confiável |
| Crédito acum. zerado | Reimporte o PDF do período; o valor vem do *Resumo do saldo de crédito por unidade* |
| Período “duplicado — ignorado” | Normal se o mês já foi importado; limpe o banco e reimporte se quiser recarregar |
| Gráfico em branco no PDF impresso | No diálogo de impressão, ative **Gráficos de fundo** |
| Dados sumiram após deploy | Confirme volume persistente em `/data` no Easypanel |

---

## Dados extraídos do PDF

- **Consumo (13 meses):** tabela histórica por código de cliente  
- **Geração:** energia injetada no mês, saldo anterior e acumulado  
- **Crédito acumulado:** seção *RESUMO DO SALDO DE CRÉDITO POR UNIDADE* (saldo atual de cada unidade consumidora)

## Deploy

Implantado pelo Coolify em `coolify.alxit.com.br`, projeto `alxit`, na contabo2.
Push na `main` reimplanta sozinho, via webhook do GitHub. O banco SQLite fica no
volume persistente montado em `/data`, então sobrevive aos redeploys.
