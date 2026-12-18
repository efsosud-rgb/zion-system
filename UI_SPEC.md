# Zion System — Especificação da UI (Tkinter)

Projeto em `/home/hatch/workspace/zion-system/`. Leia `CONTRACT.md` e o código existente
(`zion/services.py`, `zion/db.py`, `zion/seed.py`, `zion/config.py`, `zion/theme.py`,
`zion/assets.py`, `zion/nfce.py`, `zion/hardware/`) ANTES de escrever qualquer linha — as
assinaturas já existem e devem ser usadas, não reinventadas.

## Arquivos a criar
- `zion/ui/__init__.py`
- `zion/ui/app.py` — janela principal, navegação por abas/menu lateral, estado da sessão
- `zion/ui/login.py` — tela de login (ver layout abaixo)
- `zion/ui/pdv.py` — frente de loja
- `zion/ui/cadastros.py` — produtos, clientes, fornecedores, usuários (CRUD em abas ou janelas)
- `zion/ui/estoque.py` — estoque: lista, entrada/saída/ajuste, alertas, histórico
- `zion/ui/financeiro.py` — DRE, fluxo de caixa, lançamentos, contas a pagar/receber
- `zion/ui/caixa.py` — abertura/fechamento, sangria/suprimento, relatório de fechamento
- `zion/ui/configuracoes.py` — empresa, balança, impressora, TEF, NFC-e, backup/restore
- `zion/ui/dashboard.py` — painel inicial
- `zion/ui/widgets.py` — helpers (janela modal, confirmação, entrada monetária, tabela)
- `main.py` — entry point na raiz: init_db + seed_demo + App().mainloop()

## Regras gerais
- Tkinter puro (stdlib). Paleta de `zion/theme.py`. Textos em pt-BR.
- Toda ação sensível chama `services.require_permission(user, perm)` ANTES de executar e
  mostra `messagebox.showerror("Sem permissão", ...)` se falhar. Erros de regra
  (`ValueError` dos services) aparecem em `messagebox.showerror` com a mensagem.
- Nenhuma tela trava sem caixa aberto: o PDV verifica `get_open_cash_register` e oferece
  abrir o caixa (tela de caixa) quando não houver.
- Dinheiro: formatar com `f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")`
  (ou helper em widgets.py `brl(v)`).
- O app deve abrir mesmo sem display para teste? NÃO — o smoke test usará xvfb-run.
  Mas `main.py` deve aceitar `--smoke` (abre a janela e fecha sozinho após 2 s, para teste
  automatizado) e `--db :memory:` (banco em memória, útil para testes).
- Não importar pyserial/escpos diretamente na UI (só via `zion.hardware`).

## Tela de login (`zion/ui/login.py`)
Reproduzir a imagem de referência (tela enviada pelo cliente):
- Janela 1100x650, sem redimensionamento estranho. Esquerda (45%): fundo `BROWN_DARK`,
  topo com quadrado dourado + "Zion System" e "Gestão inteligente para pet shops" (pequeno);
  no meio: "GARCIA RAÇÕES" (dourado, letras espaçadas, pequeno), "Sua loja inteira." (branco,
  grande, negrito), "Um único sistema." (dourado, grande, negrito); abaixo texto cinza claro:
  "Vendas, estoque, financeiro e NFC-e em uma operação simples, rápida e feita para a sua rotina.";
  selos em linha: "PDV ágil", "Venda a granel", "Acesso seguro"; rodapé: "Funciona localmente,
  mesmo sem internet."
- Direita (55%): fundo `CREAM_LIGHT`, centralizado: logo Garcia Rações (via
  `assets.get_logo_image`, 110x110, com fallback para um círculo dourado com "GR" se None);
  "BEM-VINDO AO ZION SYSTEM" (dourado, pequeno, espaçado); "Acesse sua conta" (grande,
  negrito, marrom); "Entre com seu usuário e PIN de acesso." (cinza); campos "Usuário"
  (pré-preenchido `admin`) e "PIN de acesso" (show="•", pré-preenchido `1234`? NÃO —
  deixar vazio; o usuário digita; dica na caixa de demonstração); botão dourado
  "Entrar no sistema ›" (largura do formulário); caixa bege com borda: "Acesso de
  demonstração — Usuário admin e PIN 1234. Altere o PIN antes de usar na loja."
- Enter no PIN entra. Erro: "Usuário ou PIN inválidos." Login OK → callback `on_login(user)`.
- A autenticação usa `services.authenticate(conn, username, pin)`.

## App principal (`zion/ui/app.py`)
- Após login: janela maximizada com barra superior marrom (logo pequeno "Zion System",
  nome da empresa, usuário logado + papel, botão "Sair / trocar usuário", relógio) e menu
  lateral esquerdo marrom-escuro com botões: Dashboard, PDV (F2), Produtos, Estoque,
  Clientes, Financeiro, Caixa, NFC-e, Usuários, Configurações. Itens de menu escondidos
  conforme permissão (ex.: Financeiro só com `financeiro.ver`; Usuários só com
  `usuario.gerenciar`; Configurações só com `config.alterar`).
- Área de conteúdo troca o frame conforme o menu. Atalhos globais: F2 PDV, F5 Dashboard,
  Esc volta ao Dashboard.
- `App(conn, user)` recebe conexão e usuário; `main.py` cria conexão, init_db, seed.

## Dashboard (`zion/ui/dashboard.py`)
- Cards: Vendas de hoje (R$ e nº de vendas), Ticket médio, Itens com estoque baixo (nº),
  Caixa atual (aberto/fechado + saldo esperado).
- Top 5 produtos do mês (nome + qtd + total) e últimas 5 vendas (data, total, método).
- Botões rápidos: "Nova venda (F2)", "Abrir/Fechar caixa", "Cadastrar produto".
- Usar `services.sales_report` e `services.get_low_stock`.

## PDV (`zion/ui/pdv.py`) — a tela mais importante
Layout: esquerda = busca + lista de itens da venda; direita = totais + pagamento.
- Campo de busca com foco permanente: digitar nome ou código de barras + Enter adiciona
  o produto (se 1 resultado, adiciona direto; se vários, mostra lista para escolher com
  setas+Enter; se nenhum, aviso "Produto não encontrado").
- Produto a granel (`bulk=1`): ao adicionar, perguntar quantidade em kg — oferecer botões
  rápidos 250g / 500g / 1kg / 2,5kg / 5kg / 10kg + campo livre + botão "Pesar" (lê
  `hardware.get_scale(settings).read_weight()`; se balança simulada sem peso setado, usar
  1,0 kg e avisar que é simulação).
- Lista de itens: colunas Produto, Qtd, Preço unit., Total. Teclas: F3 remove item selecionado,
  F4 altera quantidade, F5 altera preço (só com `preco.alterar` — pedir PIN do gerente?
  NÃO: verificar permissão do usuário logado; se não tiver, erro "Sem permissão para
  alterar preço"), F6 aplica desconto % na venda (acima de 10% exige `desconto.alto`).
- Totais: Subtotal, Desconto, Total (grande, dourado).
- Pagamento: adicionar formas em sequência (dinheiro, Pix, débito, crédito, fiado) com valor
  cada; mostrar "Falta R$ X" / "Troco R$ Y" (troco só com dinheiro). Cliente (opcional) para
  fiado: buscar por nome; fiado sem cliente → erro.
- Finalizar (F9 ou botão "Finalizar venda"): chama `services.create_sale`; se pagamento
  incluir débito/crédito e TEF configurado (`tef.provider != 'manual'`), chamar
  `get_tef_provider(settings).pay(valor, metodo)` e só continuar se aprovado; após venda,
  perguntar "Emitir NFC-e?" → se sim, `nfce.get_nfce_provider(settings).emitir(...)`,
  salvar em `nfce_docs` (via INSERT direto usando a conexão — tabela já existe) e mostrar
  DANFE texto em janela + botão "Imprimir cupom" (`hardware.get_printer(settings)` com
  `format_receipt`); limpar a venda e voltar o foco para a busca.
- Cancelar venda em curso (F8): limpa os itens com confirmação.
- Se não houver caixa aberto, mostrar aviso e botão "Abrir caixa".

## Cadastros (`zion/ui/cadastros.py`)
- Abas (ttk.Notebook): Produtos, Clientes, Fornecedores, Usuários.
- Produtos: tabela (nome, código, categoria, unidade, preço venda, estoque) + busca;
  formulário Novo/Editar: nome, código de barras, categoria, unidade (kg/un/pct/g),
  preço custo, preço venda (mostrar margem %), estoque, estoque mínimo, checkbox
  "Venda a granel", ativo. Salvar exige `produto.cadastrar`/`produto.editar`.
- Clientes: nome, CPF/CNPJ, telefone, endereço, limite de fiado, ativo.
- Fornecedores: nome, CNPJ, telefone, e-mail.
- Usuários: nome, login, PIN (campo de senha; ao editar, vazio = manter), papel
  (administrador/gerente/caixa/estoque), ativo. Exige `usuario.gerenciar`. PIN salvo com
  `db.hash_pin`. Nunca mostrar o hash.
- Todos os CRUDs usam SQL direto com a conexão (INSERT/UPDATE/SELECT) + `conn.commit()`.

## Estoque (`zion/ui/estoque.py`)
- Tabela de produtos com estoque, mínimo e status (OK/BAIXO em vermelho).
- Botões: Entrada, Saída, Ajuste (pedir quantidade + motivo; usa `services.adjust_stock`),
  Histórico (janela com `stock_moves` do produto, últimos 50).
- Seção "Estoque baixo" em destaque com `services.get_low_stock`.

## Financeiro (`zion/ui/financeiro.py`)
- Filtros por período (data início/fim, padrão: mês atual).
- Abas: DRE (receitas, CMV, despesas, resultado, margem — via `services.dre`),
  Fluxo de Caixa (previsto/realizado + lista de entradas/saídas — via `services.cash_flow`),
  Lançamentos (tabela de `finance_entries` + Novo lançamento: tipo, categoria, descrição,
  valor, vencimento — via `services.add_finance_entry`), Contas a pagar/receber
  (lançamentos com `paid_date` vazio; botão "Dar baixa" preenche `paid_date` com hoje).
- Botão "Exportar CSV" em cada aba de lista (salva via `filedialog.asksaveasfilename`).

## Caixa (`zion/ui/caixa.py`)
- Estado atual: aberto (por, desde, fundo) ou fechado.
- Abrir caixa: valor do fundo de troco (padrão 100,00) → `services.open_cash_register`.
- Sangria / Suprimento: valor + motivo → `services.register_cash_move`.
- Fechar caixa: mostrar esperado (abertura + dinheiro − sangrias + suprimentos), campo
  "valor contado" → `services.close_cash_register`; mostrar diferença (verde/vermelho) e
  relatório de fechamento em janela (totais por método de pagamento do caixa, via SQL
  em `sale_payments` + `sales` do caixa).

## NFC-e (`zion/ui/nfce.py` — pode ficar dentro de app.py se preferir, mas prefira arquivo próprio)
- Integrar na UI como tela "NFC-e": lista de `nfce_docs` (número, série, chave, status,
  data), botões Consultar / Cancelar (justificativa) / Inutilizar (número + justificativa),
  usando `nfce.get_nfce_provider(settings)`.
- Aviso visível no topo: "MODO DEMONSTRAÇÃO — as NFC-e emitidas aqui NÃO têm valor fiscal.
  Para emitir de verdade é preciso certificado digital A1 e homologação na SEFAZ (ver README)."
- A tela de configurações de NFC-e fica em Configurações (emitente, ambiente, série).

## Configurações (`zion/ui/configuracoes.py`)
- Abas: Empresa (nome, CNPJ, endereço, telefone), Balança (modo simulada/serial, porta,
  baud, botão "Testar leitura"), Impressora (tipo usb/rede/sistema, dados, botão
  "Imprimir teste"), TEF (provedor mock/clisitef/paygo/manual, botão "Testar"),
  NFC-e (ambiente, série, emitente, caminho do certificado A1, contingência),
  Backup (botão "Fazer backup agora" — copia `zion.db` para pasta `backups/` com data/hora;
  "Restaurar backup" — escolhe arquivo .db e substitui após confirmação e após fechar a
  conexão? NÃO: restaurar exige reiniciar o app — copiar o arquivo e avisar "Reinicie o
  sistema"; implementar a cópia e a mensagem).
- Salvar via `config.save_settings(conn, settings)`; exigir `config.alterar`.
- Mostrar também "Sobre": versão, "Zion System 1.0.0 — Garcia Rações", dados de demonstração.

## Testes de fumaça
- Criar `tests/test_ui_smoke.py` (pytest): SEM abrir janela real — testar que todos os
  módulos importam (`import zion.ui.app` etc.), que `brl()` formata certo, e que o PDV
  pode ser instanciado sob Xvfb? Se for complexo, ao menos: imports + `main.py --help`?
  Melhor: teste que roda `python3 main.py --smoke` sob xvfb-run e verifica saída 0.
  Implementar `--smoke` em main.py: abre login, faz login automático admin/1234 em banco
  temporário, abre Dashboard e fecha após ~1,5 s. O teste usa `subprocess` + `xvfb-run`
  (disponível nesta máquina) e pula (pytest.skip) se xvfb-run não existir.
- Rodar `PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest tests/ -q`
  até tudo passar, e `xvfb-run -a python3 main.py --smoke` manualmente para conferir.

## Regras finais
- Não mexer em `zion/db.py`, `zion/services.py`, `zion/seed.py`, `zion/config.py`,
  `zion/hardware/`, `zion/nfce.py`, `zion/assets.py`, `zion/theme.py`, `tests/test_core.py`,
  `CONTRACT.md`. Não criar arquivos fora de `~/workspace/zion-system/`.
- Ao terminar, reporte: arquivos criados, resultado dos testes e do smoke test, e qualquer
  divergência desta especificação.
