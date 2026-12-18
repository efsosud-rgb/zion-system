# Zion System — Gestão inteligente para pet shops

ERP local para a loja de rações **Garcia Rações**, feito para rodar no PC da loja,
**sem precisar de internet**. Vendas no balcão (PDV), venda a granel com balança,
emissão de NFC-e, financeiro, caixa, estoque e cadastros — tudo em um único sistema.

> **Versão 1.4.1** — corrige o crash do `ZionSystem.exe` ao abrir no Windows (o import do python-escpos podia levantar `FileNotFoundError` no .exe; agora um escpos quebrado ou ausente cai para a impressão pelo sistema, sem matar o app). O sistema já vende, controla estoque e caixa
> de verdade, com log estruturado e métricas locais (menu "Logs e métricas"),
> validação centralizada de cadastros e NFC-e, fidelidade com pontos,
> promoções automáticas no PDV e curva ABC. A tela de login usa a capa do
> Chow Chow 3D da Garcia Rações. A emissão de NFC-e e o TEF estão em modo
> demonstração/integração documentada
> (ver [Limites honestos](#limites-honestos)).

## Baixar e usar (sem instalar nada)

1. Vá em [**Releases**](https://github.com/efsosud-rgb/zion-system/releases) e baixe
   o arquivo `ZionSystem.exe` da versão mais recente.
2. Copie o `.exe` para uma pasta no PC da loja (ex.: `C:\ZionSystem\`) e execute.
3. Na primeira execução o sistema cria o banco de dados (`zion.db`) na mesma pasta e
   carrega dados de demonstração da Garcia Rações.
4. Entre com as credenciais de demonstração abaixo e **altere o PIN do admin antes de
   usar na loja** (menu Usuários).

### Acesso de demonstração

| Usuário | PIN | Papel |
|---|---|---|
| `admin` | `1234` | Administrador (tudo) |
| `gerente` | `2345` | Gerente (tudo, exceto gerenciar usuários) |
| `caixa` | `3456` | Operador de caixa (vender, abrir/fechar caixa) |
| `estoquista` | `4567` | Estoque (produtos e ajustes) |

Os dados de demonstração (15 produtos, 3 clientes, 2 fornecedores) podem ser apagados
em Configurações → Backup, ou simplesmente excluindo o arquivo `zion.db` com o sistema
fechado — na próxima abertura ele é recriado vazio (sem os dados demo, se você apagar
também a marca `seed.demo`... na prática: apague os produtos/clientes pelas telas de
cadastro, ou peça ajuda ao suporte).

## Módulos

| Módulo | O que faz |
|---|---|
| **Dashboard** | Vendas do dia, ticket médio, estoque baixo, top produtos, últimas vendas |
| **PDV (frente de loja)** | Pesquisa por nome ou código de barras (o leitor funciona como teclado — basta bipar), mais de uma forma de pagamento por venda (dinheiro, Pix, débito, crédito, fiado), alteração de preço manual (com permissão), quantidade, desconto, cancelamento de item, atalhos de teclado (F2 PDV, F3 remover item, F4 quantidade, F5 preço, F6 desconto, F8 cancelar venda, F9 finalizar) |
| **Venda a granel / balança** | Produtos por kg com gramaturas rápidas (250 g, 500 g, 1 kg, 2,5 kg, 5 kg, 10 kg) ou peso digitado; botão **Pesar** lê a balança serial (RS-232) e lança o peso na venda; sem balança, usa o modo simulado |
| **NFC-e** | Emissão, consulta, cancelamento e inutilização, geração de XML e DANFE simplificado. Hoje em **modo demonstração** (ver limites) |
| **Impressora** | Cupom e DANFE em impressora térmica 80 mm (ESC/POS via USB/rede) ou impressão pelo diálogo do sistema / arquivo, quando não há impressora |
| **TEF** | Pagamento por cartão via TEF quando configurado (CliSiTef/PayGo); sem TEF, o pagamento por cartão é registrado manualmente |
| **Financeiro** | DRE (receitas, CMV, despesas, resultado), fluxo de caixa (previsto/realizado), lançamento de despesas e receitas, contas a pagar/receber, exportação CSV |
| **Caixa** | Abertura com fundo de troco, sangria, suprimento, fechamento com conferência (esperado × contado) e relatório; não é possível vender sem caixa aberto |
| **Produtos** | Nome, código de barras, categoria, unidade (kg, un, pct, g), custo, preço de venda, margem, estoque mínimo, venda a granel, ativo |
| **Estoque** | Entrada/saída/ajuste, baixa automática na venda (inclusive fracionada em kg), alerta de estoque mínimo, histórico de movimentações |
| **Clientes** | Nome, CPF/CNPJ, telefone, endereço, limite de fiado, histórico de compras |
| **Fornecedores** | Cadastro simples para controle de compras |
| **Usuários e permissões** | Papéis Administrador / Gerente / Operador de caixa / Estoque, com permissões granulares (alterar preço, cancelar venda, desconto acima de 10%, abrir/fechar caixa, financeiro, cadastrar produto, gerenciar usuários). Toda ação sensível é registrada em auditoria |
| **Logs e métricas** | Log estruturado local de cada operação (operação, usuário, duração, erro) em `logs/zion.log` ao lado do banco, com rotação automática, e tela "Logs e métricas" com vendas de hoje, tempo médio do PDV, erros por operação e vendas por dia. Nada é enviado para a internet |
| **Validação de cadastros** | Validação centralizada em `zion/services.py`: preços, estoque e limites nunca negativos; CPF/CNPJ com dígitos verificadores; e-mail com formato válido; PIN de 4 a 8 dígitos; CNPJ do emitente validado na NFC-e (obrigatório em produção). Mensagens de erro claras em pt-BR |
| **Capa do login** | Arte do Chow Chow dourado em 3D na loja pet (`zion/assets/capa_zion.png`, 495×650, com véu escuro embutido nas faixas de texto) como fundo do painel esquerdo do login; sem o arquivo, o login volta ao painel marrom sólido |
| **Fidelidade** | Pontos por real gasto (padrão: 1 ponto a cada R$ 10,00) e resgate como desconto (padrão: 100 pontos = R$ 5,00, só blocos completos). O PDV mostra o saldo do cliente e resgata na hora de fechar a venda; o cupom registra pontos ganhos e resgatados; o cancelamento da venda estorna os pontos. Configuração em "Fidelidade e promoções" (exige `config.alterar`) |
| **Promoções** | Desconto % por produto ou por categoria, com vigência, aplicado automaticamente no PDV (vale o maior % quando há mais de uma). O desconto de promoção não conta no limite de 10% do desconto manual. Cadastro em "Fidelidade e promoções" (exige `produto.editar`) |
| **Curva ABC** | Aba "Curva ABC" no Financeiro: produtos ordenados por receita no período, com % da receita, % acumulado e classe (A até 80%, B até 95%, C o restante), com exportação CSV |
| **Sincronização com o mobile** | Fila local offline-first (`sync_queue`): produtos, clientes, vendas e movimentos de estoque são enfileirados e enviados ao Supabase (direto ou via Worker Cloudflare gratuito), e as mudanças da nuvem são baixadas na tela **Sincronização** (status, pendentes, última sincronização, testar conexão). Conflito: última escrita vence por `updated_at` (produtos/clientes); vendas nunca são sobrescritas. Sem configuração, o sistema segue 100% local/offline. Passo a passo gratuito em `SYNC.md` |

## Configuração de hardware

Tudo em **Configurações** dentro do sistema (nenhum arquivo para editar na mão):

- **Balança**: modo `simulada` (para demonstração — digite o peso ou use o padrão) ou
  `serial` (informe porta COM e baud rate, ex.: `COM3`, `9600`). Protocolo: linhas de
  texto com o peso em kg (ex.: `1.250 kg`, `ST,GS, 2.500kg`); o sistema aguarda o peso
  estabilizar (duas leituras iguais).
- **Impressora**: térmica ESC/POS via USB (informe Vendor ID e Product ID) ou rede
  (host + porta 9100), ou `sistema` (salva o cupom em arquivo e abre o diálogo de
  impressão do Windows).
- **TEF**: provedor `mock` (demonstração — aprova tudo), `manual` (só registra),
  `clisitef` ou `paygo` (exigem o software do fornecedor instalado no PC — ver
  `zion/hardware/tef.py` para os passos de integração).
- **NFC-e**: ambiente (homologação/produção), série, dados do emitente, caminho do
  certificado digital A1 (`.pfx` + senha). Sem certificado, o sistema emite apenas
  documentos de **demonstração, sem valor fiscal**.

## Rodar a partir do código

Requisitos: Python 3.11+ (testado em 3.11 e 3.12).

```bash
git clone https://github.com/efsosud-rgb/zion-system.git
cd zion-system
python -m venv .venv
# Windows: .venv\Scripts\activate | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Testes:

```bash
pip install pytest
python -m pytest tests/ -q
```

Smoke test da interface (precisa de display ou Xvfb no Linux):

```bash
python main.py --smoke   # abre, faz login demo e fecha sozinho
```

## Gerar o executável Windows

O `.exe` é gerado automaticamente pelo GitHub Actions a cada push na branch `main`
e a cada tag `v*` (ver `.github/workflows/build-windows.yml`): o workflow roda os
testes, empacota com PyInstaller (`--onefile --windowed`) e publica o
`ZionSystem.exe` como artefato e, nas tags, como **Release**.

Para gerar localmente no Windows:

```bash
pip install -r requirements.txt
pyinstaller zion.spec
# o executável fica em dist\ZionSystem.exe
```

## Estrutura do projeto

```
zion-system/
├── main.py                  # ponto de entrada
├── zion/
│   ├── __init__.py          # versão
│   ├── db.py                # SQLite: schema, conexão, hash de PIN
│   ├── services.py          # regras de negócio (vendas, caixa, financeiro, permissões)
│   ├── seed.py              # dados de demonstração da Garcia Rações
│   ├── config.py            # configurações (balança, impressora, TEF, NFC-e, empresa)
│   ├── theme.py             # paleta marrom/dourado/creme
│   ├── assets.py            # logomarca Garcia Rações embutida + capa
│   ├── assets/
│   │   └── capa_zion.png    # capa do login (Chow Chow 3D, 495×650;
│   │                        #   original 1920×1080 em
│   │                        #   workspace/your_files/zion-system-capa/)
│   ├── observability.py     # log estruturado local + métricas (vendas/dia,
│   │                        #   tempo do PDV, erros por operação)
│   ├── sync.py              # sincronização offline-first com o mobile
│   │                        #   (fila local, Supabase + Worker Cloudflare)
│   ├── nfce.py              # provedor NFC-e (demonstração + chave de acesso)
│   ├── hardware/
│   │   ├── scale.py         # balança serial + simulada
│   │   ├── printer.py       # impressora térmica ESC/POS + fallback
│   │   └── tef.py           # TEF (mock + stubs CliSiTef/PayGo)
│   └── ui/                  # telas Tkinter (login, PDV, dashboard, cadastros,
│                            #   fidelidade e promoções, logs e métricas,
│                            #   sincronização, ...)
├── sync/
│   ├── cloudflare-worker.js # Worker Cloudflare (proxy + cache do Supabase)
│   └── supabase_schema.sql  # SQL das tabelas do Supabase
├── SYNC.md                  # passo a passo gratuito (Supabase + Cloudflare)
├── tests/                   # pytest (núcleo + fidelidade/promoções + sync + smoke da UI)
├── .github/workflows/build-windows.yml
├── zion.spec                # PyInstaller
└── requirements.txt
```

## Paleta

Extraída da logomarca da Garcia Rações: marrom escuro `#2E1A0E`, dourado `#D9A441`,
creme `#F7F3EA`.

## Limites honestos

- **NFC-e real ainda não emite.** O módulo implementa o fluxo completo (XML, DANFE,
  consulta, cancelamento, inutilização, chave de acesso com dígito verificador), mas o
  provedor atual é de **demonstração**: os documentos gerados são claramente marcados
  como "sem valor fiscal". Para emitir de verdade é preciso: certificado digital A1
  da empresa, credencial na SEFAZ-RJ, homologação do software e integração com uma
  biblioteca de emissão (ex.: `pynfe`) — o ponto de integração está documentado em
  `zion/nfce.py` (`get_nfce_provider`).
- **TEF real ainda não processa.** O `MockTEF` aprova pagamentos para demonstração.
  Os stubs `CliSiTefTEF` e `PayGoTEF` documentam a integração; é preciso o software
  do fornecedor (CliSiTef ou PayGo) instalado e homologado no PC da loja.
- **Balança e impressora** dependem do modelo instalado na loja; o protocolo de balança
  cobre os formatos de texto mais comuns, mas pode precisar de ajuste para o modelo
  específico (ver `zion/hardware/scale.py`, função `parse_weight_line`).
- **Backup**: o banco é um único arquivo `zion.db`. O backup automático copia esse
  arquivo para a pasta `backups/`. Guarde uma cópia fora do PC (pen drive/nuvem).
- **Logs e métricas**: o log (`logs/zion.log`) guarda só operação, usuário,
  duração e erro — sem dados de clientes ou valores de venda em detalhe. As
  métricas de tempo são da sessão atual (em memória); ao fechar o app, o
  histórico de durações fica só no arquivo de log. O backup automático não
  copia a pasta `logs/` — guarde-a junto com o banco quando pedir suporte.
- **Fidelidade e promoções**: os pontos são contados a partir do total pago
  da venda (depois de todos os descontos) e só valem para vendas com cliente
  informado. O resgate é limitado ao total da venda e só consome blocos
  completos (o resto dos pontos fica com o cliente). A promoção é aplicada
  por item no preço cheio — se o operador também der desconto manual no
  item, a promoção incide sobre o que sobrar. A curva ABC usa a receita
  dos itens (preço já com os descontos da venda).
- **Capa do login**: a capa é um arquivo PNG dentro do pacote
  (`zion/assets/capa_zion.png`, incluído no `.exe` via `zion.spec`). Se o
  arquivo for apagado, o login continua funcionando com o painel marrom
  sólido — a capa nunca trava a abertura do sistema.
- **Sincronização**: offline-first e manual (botão "Sincronizar agora") — não é
  tempo real. Vão para a nuvem produtos, clientes, vendas (com itens e
  pagamentos) e movimentos de estoque; não vão usuários/PINs, financeiro,
  fidelidade/promoções, NFC-e nem logs. Conflitos: última escrita vence por
  `updated_at` (produtos/clientes); vendas são append-only. Limites do plano
  gratuito: Supabase 500 MB de banco (o projeto pausa após 1 semana sem uso
  e reativa sozinho) e Cloudflare Workers 100 mil requisições/dia. Com a
  sincronização desligada, o sistema é **monousuário e local** (um PC, um
  caixa por vez), sem nenhuma chamada de rede. Detalhes em `SYNC.md`.

## Licença

Uso interno da Garcia Rações. Código aberto para estudo e adaptação.
