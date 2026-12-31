# Controle de Caixa

Sistema web de controle financeiro empresarial (MVP), voltado a pequenos
comerciantes (bares, mercearias, padarias, lanchonetes). Construído com
Django, Django Templates, Bootstrap 5, JavaScript puro e PostgreSQL.

## Tecnologias

- Python 3.11+ e Django 5.2
- Django Templates + Bootstrap 5 (via CDN)
- JavaScript puro (sem frameworks)
- Apache ECharts 6.1.0 para gráficos, distribuído localmente
- PostgreSQL
- PWA (Web App Manifest + Service Worker)

## Instalação

```bash
# 1. Criar e ativar um ambiente virtual (recomendado)
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate    # Linux/Mac

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Copiar o arquivo de variáveis de ambiente
copy .env.example .env         # Windows
# cp .env.example .env          # Linux/Mac
```

Edite o arquivo `.env` com os valores adequados ao seu ambiente. Nunca
versione o arquivo `.env` com segredos reais.

## Banco de dados e migrações

```bash
python manage.py migrate
```

### Conexão ao PostgreSQL

Instale as dependências de `requirements.txt` e configure `DATABASE_URL`
no `.env` com a URL PostgreSQL fornecida pelo serviço, incluindo os
parâmetros TLS exigidos. Não compartilhe ou versione credenciais.
Há uma única credencial de banco (`DATABASE_URL`), usada pela aplicação, pelas
migrações e pelos testes. Proteja o arquivo `.env`: quem puder lê-lo terá
acesso total ao banco.

Antes do corte, faça e teste um backup consistente, ensaie a migração e
reconcilie os dados. Não execute `migrate` ou testes contra um banco de
produção sem avaliar o destino e as permissões. Use um banco ou branch
descartável para testes. O isolamento entre empresas depende das validações
e filtros do código (não há RLS no banco).

O procedimento de auditoria, ensaio, corte e reversão está em
[`docs/migracao-postgresql.md`](docs/migracao-postgresql.md).

### Alternativa SQLite (somente desenvolvimento)

Em uma máquina ou servidor de **desenvolvimento isolado**, é possível usar
SQLite sem instalar/configurar um servidor PostgreSQL, trocando apenas a
variável `DATABASE_URL` no `.env`:

```
DATABASE_URL=sqlite:///db.sqlite3
```

Nenhuma outra alteração é necessária — `python manage.py migrate` e
`python manage.py runserver` funcionam normalmente com esse banco. **Não use
essa opção em produção nem em ambientes com múltiplos usuários simultâneos**:
o SQLite trava o banco inteiro durante escritas concorrentes e não possui as
constraints de integridade reforçadas no banco (ex.: chaves estrangeiras por
trigger) usadas pelo PostgreSQL — por isso alguns testes específicos de
integridade entre empresas (`apps/core/test_tenant_foreign_keys.py`) são
pulados automaticamente quando o banco não é PostgreSQL. O PostgreSQL
continua sendo o banco padrão e obrigatório para produção.

## Criar o usuário administrador (vinculado a uma empresa)

O sistema exige que cada usuário esteja vinculado a exatamente uma empresa
(`Business`). Use o comando de gerenciamento abaixo para criar o primeiro
usuário já vinculado:

```bash
python manage.py create_business_user --username admin --password "SENHA_FORTE" --business "Nome do Estabelecimento" --superuser
```

- Omita `--superuser` se não precisar de acesso ao `/admin/`.
- Repita o comando com um novo `--business` para cada novo estabelecimento.

### Restringir um usuário apenas ao lançamento de Receitas (grupo "Operador")

Para que um usuário (ex: um funcionário) só possa lançar Receitas, sem ver
Maquininhas, Clientes, Contas a pagar, Planejamento ou Projeção:

1. Acesse `/admin/auth/group/` e crie (ou confirme que já existe) um grupo
   chamado exatamente **Operador**.
2. Em `/admin/auth/user/`, edite o usuário desejado e adicione-o ao grupo
   **Operador**, na seção "Grupos".
3. O usuário deve continuar vinculado à empresa normalmente (`BusinessOwner`).

A partir disso, qualquer tentativa de acessar views fora do lançamento de
Receitas (Maquininhas, cancelamento de receitas, Clientes, Contas a pagar,
Planejamento, Projeção) retorna erro 403, e esses links desaparecem do
menu para esse usuário. Superusuários nunca são afetados por essa restrição,
mesmo que estejam no grupo.

O cancelamento de uma receita é uma decisão gerencial: o grupo Operador não
pode cancelar receitas (bloqueado no backend, de forma fixa).

O grupo Operador também pode usar **Comandas** (abrir, lançar e remover itens
e fechar). Cancelar comandas, gerenciar produtos e ajustar estoque são
permitidos apenas ao dono.

## Executar o sistema

```bash
python manage.py runserver
```

Acesse `http://127.0.0.1:8000/` e faça login com o usuário criado.

### Implantação de teste no Render

Crie um Web Service Python vinculado ao repositório. Utilize um PostgreSQL
separado para testes e confirme seu destino antes de executar migrações.

- Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput`
- Start command: `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`

Configure no Render, sem adicionar segredos ao Git:

- `DJANGO_DEBUG=False`
- `DJANGO_SECRET_KEY`: chave aleatória forte e exclusiva do ambiente.
- `DJANGO_ALLOWED_HOSTS`: domínio do serviço, sem `https://`.
- `DJANGO_CSRF_TRUSTED_ORIGINS`: origem completa, por exemplo `https://seu-servico.onrender.com`.
- `DATABASE_URL`: URL PostgreSQL com TLS.
- `DJANGO_SECURE_COOKIES=True`, `DJANGO_TRUST_PROXY_HTTPS=True` e
  `DJANGO_SECURE_SSL_REDIRECT=True`.

Execute `python manage.py migrate` separadamente, apontando para o banco de
teste confirmado. O build não aplica migrações.
Crie um usuário com empresa vinculada usando `create_business_user`; evite
passar senhas reais por comandos que possam ser registrados em histórico.

Teste login, arquivos estáticos, operações com dados fictícios e isolamento
entre empresas. Revogue e substitua credenciais previamente expostas antes de
publicar. O serviço não foi validado para produção: o Admin padrão pode
permitir alterações financeiras diretas e o isolamento depende do código.

### PostgreSQL e isolamento empresarial

Neste ambiente, o `.env` contém a `DATABASE_URL` do PostgreSQL. O comando
normal `python manage.py runserver` usa essa configuração, salvo se variáveis
de ambiente a sobrescreverem.

Gravações são feitas no PostgreSQL configurado. O Admin padrão depende das
permissões Django e pode permitir acesso e alterações financeiras diretas.
Restrinja seu acesso a pessoas autorizadas e use as telas próprias para
operações financeiras. O isolamento por empresa, o Admin e os demais fluxos
precisam de revisão antes de uso em produção. Veja
[`docs/migracao-postgresql.md`](docs/migracao-postgresql.md).

## Executar os testes automatizados

Não execute testes contra o banco PostgreSQL de uso da aplicação. Configure
a URL de um banco ou branch descartável, defina-a como `DATABASE_URL`
somente na sessão de testes e execute `python manage.py test`.
O usuário precisa ter permissão de criar o banco de testes do Django.

**Nota de performance**: a suíte usa `MD5PasswordHasher` em vez do
`PBKDF2PasswordHasher` padrão do Django **apenas durante os testes**
(ativado automaticamente em `config/settings.py` quando o comando é
`manage.py test`, nunca em produção). PBKDF2 é intencionalmente lento
(resistência a força bruta) e, como a suíte cria dezenas de usuários via
`User.objects.create_user(...)`, isso reduziu o tempo total de execução
de ~5 minutos para ~5 segundos, sem qualquer impacto na segurança real
do sistema (o hasher de produção nunca é alterado).

Os testes cobrem, entre outros pontos exigidos pelo `AGENTS.md`:

- Isolamento de dados entre empresas e bloqueio de acesso cruzado.
- Autenticação e vínculo obrigatório usuário-empresa.
- Receitas: cálculo de taxa (bruto, taxa e líquido) com arredondamento em
  centavos, taxas distintas de débito e crédito, taxa da época preservada
  quando a maquininha é alterada, Pix e dinheiro sem taxa.
- Rejeição de receita sem maquininha no cartão, com maquininha de outra
  empresa ou inativa, e de valores inválidos.
- Cancelamento de receita (preserva histórico, não pode ser repetido) e
  exclusão das receitas canceladas dos totais.
- Fiado lançado direto, pagamentos parciais e totais (FIFO) sem gerar receita.
- Contas a pagar: marcar como paga, reabrir e exclusão (inclusive de séries).
- Planejamento por dia da semana respeitando o calendário real, com
  os indicadores Receita líquida (das Receitas lançadas) e Gastos
  (despesas pagas).
- Receitas a receber (fixa, semanal, parcelada e avulsa): geração sem
  duplicar datas, previsões fora dos totais, confirmação com taxa da época,
  desfazer recebimento e permissões do Operador.
- Projeção mensal baseada no histórico de receitas e contas pagas.
- Estoque por movimentos (entrada, perda, ajuste, saída por venda e estorno),
  imutabilidade dos movimentos e isolamento entre empresas.
- Comandas: preço copiado para o item, baixa de estoque ao lançar o item,
  bloqueio de item sem estoque suficiente, pagamento dividido com soma
  igual ao total, geração de Receitas no fechamento, cancelamento com estorno
  de estoque e das Receitas, proteção das Receitas de comanda contra edição,
  cancelamento ou exclusão diretos, e permissões do Operador.

## Produtos, estoque e comandas

- **Produtos** (menu Produtos, somente dono): todo produto é **Pinga
  engarrafada**. O cadastro tem só três campos: **nome**, **volume de 1
  unidade** (número + mL ou L, ex.: 500 mL, 2 L) e **preço de venda**. O
  produto é ligado à Pinga automaticamente (a Pinga é criada se não existir),
  a unidade é sempre "un" e não há estoque mínimo. Todo produto controla
  estoque; o estoque inicial vem de **Engarrafar** ou de uma **entrada** manual.
- **Estoque** é o saldo dos movimentos (entrada, perda, ajuste, saída por
  venda e estorno). Movimentos nunca são editados nem apagados; erros são
  corrigidos com um novo movimento (ajuste exige motivo).
- **Movimentações do produto** (botão "Movimentações" na lista de produtos):
  mostra o saldo e o histórico do produto, no mesmo padrão do Estoque bruto,
  sem formulário de registro (o estoque entra por **Engarrafar**). Entradas,
  perdas e ajustes já existentes podem ser **desfeitos** (somente o dono): o
  sistema registra um movimento de estorno ligado ao original, o saldo volta
  ao que era e nada é apagado. Cada movimento só pode ser desfeito uma vez.
  Vendas não são desfeitas aqui: use a comanda. O **engarrafamento** tem o
  botão "Desfazer engarrafamento" no histórico do produto e no histórico do
  Estoque bruto (somente o dono); ao desfazer, a tela volta para onde você
  estava.
- **Lista de produtos:** painel com produtos ativos, garrafas em estoque e
  litros engarrafados, busca por nome e um cartão por produto (volume, preço,
  estoque e ações), em uma coluna no celular.
- **Comandas** (menu Comandas): toda comanda é aberta para um **cliente
  cadastrado** (ativo e da mesma empresa); sem cliente não há comanda. O
  cliente é escolhido digitando o nome em uma caixa de texto com pesquisa
  (sugestões dos clientes ativos), validada no backend; não há campo de
  observação. O nome do cliente identifica a comanda. A lista
  mostra comandas abertas em cartões, total em aberto e as últimas encerradas;
  o detalhe traz o lançamento de itens e, ao lado (computador) ou abaixo
  (celular), o fechamento com pagamentos. Lance itens e feche com uma
  ou mais formas de pagamento (a soma deve ser igual ao total). O estoque é
  baixado assim que o item é lançado; remover o item estorna a baixa. Se
  faltar estoque, o lançamento é recusado e a mensagem informa o saldo
  disponível; na lista de produtos da comanda, os itens sem estoque ficam
  desativados.
- Cada pagamento da comanda fechada gera uma **Receita** (com a maquininha e a
  taxa da época). O dinheiro continua sendo contado somente em Receitas.
- Receitas geradas por comanda não podem ser editadas nem canceladas na tela
  de Receitas: cancele a comanda, o que cancela as Receitas e estorna o
  estoque. O histórico é preservado.
- Preço, nome e custo são copiados para o item; alterar o produto depois não
  muda vendas antigas. Descontos e taxa de serviço não fazem parte desta versão.
- Fiado não faz parte da comanda: continua apenas como controle de dívida.

### Tanque (estoque a granel) e engarrafamento

- **Estoque bruto** (item **Estoque** do menu principal, somente dono; o
  Operador continua vendo **Engarrafar** no lugar): a tela abre
  diretamente o saldo da **Pinga**, o formulário de entrada, perda e ajuste e
  o histórico das últimas 100 movimentações. Não há cadastro de tanque nem
  escolha do líquido para compras: a Pinga é criada na primeira entrada.
  Compra e frete são opcionais, e o saldo não pode ficar negativo. Registros
  antigos de outros líquidos permanecem no banco, separados da Pinga, mas não
  são listados nessa tela; seus saldos e vínculos não são transferidos.
  A tela também mostra os **litros engarrafados em estoque**: para cada produto
  ligado a um tanque, unidades em estoque de venda × volume da garrafa, com o
  total em litros e o detalhe por produto. Vendas reduzem esse total.
- **Volume do produto:** informado em **mL ou L** no cadastro (o sistema
  converte e grava em litros). Vários produtos (500 mL, 1 L, 2 L) saem da
  mesma Pinga.
- **Limpeza de produtos antigos:** o comando
  `python manage.py remover_produtos_nao_pinga` simula (sem apagar) a remoção
  de produtos e tanques que não sejam a Pinga; só apaga com `--confirmar`, em
  uma única transação. As Receitas nunca são tocadas.
- **Engarrafar** (menu Engarrafar, dono e Operador): informe o produto e a
  quantidade de unidades. O sistema abate `unidades x volume` litros do tanque
  e soma as unidades ao estoque de venda, em uma única operação. Se faltar
  líquido no tanque, a operação é **bloqueada**.
- **Desfazer** (somente dono): devolve os litros ao tanque e retira as unidades
  do estoque de venda, sem apagar histórico. Não é permitido se parte das
  unidades já saiu do estoque de venda.
- **Compra e frete:** em cada entrada de mercadoria, informe o valor pago e o
  frete em R$ (opcionais). O sistema soma os dois e mostra, no histórico do
  líquido, o total e o custo por litro (total ÷ litros da entrada). Compra e
  frete só existem em entradas e não podem ser negativos.
- Perda no engarrafamento é registrada à parte, como perda do tanque. A venda
  em comanda baixa apenas o estoque de venda. O custo da unidade continua
  sendo informado manualmente no produto.
- Testes automatizados cobrem: bloqueio por falta de litros, conversão mL/L,
  desfazer (inclusive o bloqueio quando já houve venda), permissões do
  Operador, proteção CSRF e isolamento entre empresas.

## Relatório (menu Estoque > Relatório, somente dono)

Página `/relatorio/` com filtro de período (padrão: mês atual), botão para
imprimir ou salvar em PDF e comparação com o período anterior de mesma duração.
O **fiado não entra** no relatório.

- **Compras e investimento:** valor pago + frete das entradas no estoque bruto,
  litros comprados e **custo médio por litro** (média ponderada de todas as
  compras com valor informado até o fim do período).
- **Vendas (comandas fechadas):** litros vendidos, média de litros por dia, por
  comanda e por mês, faturamento, ticket médio, preço médio por litro, ranking
  de produtos, vendas por dia da semana e melhores clientes.
- **Lucro:** custo da mercadoria vendida = litros vendidos × custo médio por
  litro. Lucro bruto, margem, lucro por litro, resultado do período (receita
  líquida − custo da mercadoria − contas pagas) e ponto de equilíbrio em litros
  por mês.
- **Recebimentos:** bruto, taxas, líquido, taxa média real, valores por forma
  de recebimento e o que ainda está a receber (não é dinheiro que entrou).
- **Contas:** pagas, pendentes, vencidas e maiores fornecedores.
- **Estoque:** litros no tanque e engarrafados hoje, perdas, rendimento
  (vendido ÷ comprado) e cobertura em dias.
- **Cuidados:** comandas abertas e canceladas não contam; compras sem valor
  informado ficam fora do custo médio e geram aviso; sem custo médio, lucro e
  resultado não são calculados. O **volume** da garrafa é gravado em cada item
  vendido, então mudar o volume de um produto não altera litros vendidos antigos
  (itens antigos receberam o volume do produto na migração `sales.0004`).

## Cartões de crédito (menu Finanças > Cartões, somente dono)

Cadastre o cartão com o **nome** e o **dia do vencimento** (ex.: Nubank, dia 15).
Em **Cartões**, abra o cartão para ver a fatura de cada mês, navegar entre
faturas e **lançar compras** (data, descrição e valor).

- A fatura de cada mês vira uma **conta a pagar** com o vencimento do cartão,
  criada na primeira compra. Ela aparece em Contas a pagar e, quando é marcada
  como **paga**, entra nos **gastos** (Planejamento, Projeção e Relatório),
  sem contar a compra duas vezes.
- O valor da conta é sempre a soma das compras ativas da fatura. Não pode ser
  editado nem excluído em Contas a pagar (o bloqueio redireciona para a fatura);
  só pode ser marcada como paga ou reaberta lá.
- Remover uma compra preserva o histórico (ela fica riscada) e recalcula a
  fatura. Sem compras ativas, a conta fica cancelada.
- Fatura **paga** não aceita compras novas nem remoções: reabra a conta antes.
- Dia de vencimento 31 recua para o último dia dos meses mais curtos.
- O módulo não tem parcelamento de compra nem fechamento de fatura por data de
  corte: a compra vai para a fatura escolhida na tela.

## Contas a pagar recorrentes (Fixa, Semanal e Parcelada)

Na tela de Contas a pagar, ao criar uma nova conta é possível escolher
entre **Única** (comportamento padrão, igual a antes) ou um dos três
tipos de recorrência:

- **Fixa mensal**: repete todo mês em um dia fixo (ex.: aluguel, todo
  dia 10). As próximas ocorrências são geradas automaticamente sempre
  que a tela de Contas a pagar é acessada (geração "sob demanda", sem
  jobs em segundo plano), mantendo uma janela de 2 meses à frente.
- **Semanal**: repete todo(a) um dia da semana (ex.: fornecedor de pão
  às quartas), com a mesma lógica de geração sob demanda, mantendo uma
  janela de 8 semanas à frente.
- **Parcelada**: finita por natureza — todas as parcelas são geradas de
  uma vez no momento da criação, cada uma com o **mesmo valor informado**
  pelo usuário (ex.: R$ 100,00 em 6x gera 6 parcelas de R$ 100,00 cada,
  totalizando R$ 600,00) — o campo "Valor" representa o valor de cada
  parcela, não o total a ser dividido.

Cada ocorrência gerada é uma conta a pagar comum e independente (paga
ou não paga); a série é apenas o "molde" usado para gerar e,
opcionalmente, editar várias ocorrências de uma vez.

### Editar apenas 1 ocorrência vs. editar toda a série

- **Editar uma ocorrência** (tela normal de edição de conta): se o
  valor ou a data forem alterados de forma diferente do padrão da
  série, essa ocorrência é marcada como **"Alterada manualmente"** e
  nunca mais será sobrescrita por uma edição em massa da série.
- **Editar a série** (tela "Ver série completa", acessível pelo ícone
  de recorrência ao lado da descrição na listagem): aplica a mudança de
  descrição/fornecedor/valor a todas as ocorrências **futuras**, ainda
  **pendentes** e que **não** tenham sido alteradas manualmente.
  Ocorrências já pagas, canceladas ou já personalizadas nunca são
  tocadas — o histórico financeiro é sempre preservado.
- Séries parceladas não podem ter o valor/descrição editados em massa
  (mudaria o total já combinado); é possível apenas cancelar as
  parcelas restantes não pagas.
- "Cancelar ocorrências futuras" cancela apenas o que ainda não foi
  pago e pausa a geração de novas ocorrências daquela série.

### Exclusão definitiva de contas

Na listagem, o botão Excluir abre uma confirmação. Em uma série, é
possível excluir somente a ocorrência ou todas as ocorrências desde o
início do mês selecionado; os meses anteriores são preservados. A geração
automática não recria ocorrências excluídas.

Contas pagas ou não pagas podem ser excluídas, sem bloqueio. A exclusão
é definitiva e não guarda cópia. Se a conta estava paga, seu valor deixa
de entrar nos totais de gastos. Séries com datas antigas editadas sem data
original conhecida, ou com datas movidas através do limite selecionado,
são bloqueadas quando não é possível determinar o período com segurança.

### Situação da conta: paga ou não paga

Uma conta a pagar tem apenas duas situações práticas: **paga** ou **não
paga** (não há pagamento parcial nem registro separado de pagamento). Os
gastos realizados (Planejamento, Projeção e indicadores) somam o valor das
contas **pagas**, agrupadas pela **data de vencimento**; o sistema não
guarda a data em que o pagamento foi feito.

## Projeção de receitas e gastos

A análise **Projeção de receitas e gastos** permite selecionar mês e ano.
Para cada dia, o sistema calcula médias de receita líquida e despesas pagas
das até três datas anteriores com o mesmo dia do mês e dia da semana, até o
início do histórico disponível. São usadas apenas datas encerradas anteriores
ao mês projetado; receitas e pagamentos cancelados são excluídos. Dias sem
lançamentos dentro do histórico contam como zero e podem indicar dados
incompletos. Quando não há amostras, a tabela mostra valores zerados por
falta de dados, com aviso; totais sem todos os dias são apresentados como parciais.
Estimativas não são valores realizados nem garantias de resultados.

No menu **Projeção** (`/projecao/`), selecione mês e ano para consultar a
tabela diária, os totais estimados e as datas usadas em cada média. A tela
não envia dados a serviços externos.

## Receitas recebidas e a receber

Na própria tela **Receitas**, tudo está em um único lugar — sem menus secundários. A tela foi redesenhada com foco em uso pelo celular:

- **Resumo em destaque:** líquido recebido em evidência; bruto e taxas em segundo plano.
- **Chip de pendente:** valor a receber separado dos totais de entrada.
- **Formulário compacto:** botões de situação (Recebida / A receber) e forma de recebimento (Dinheiro, Pix, Débito, Crédito) em vez de selects. Campo de valor grande. Data, observação e repetição em "Mais opções" recolhível.
- **Filtros por situação:** chips deslizáveis para ver só recebidos, a receber ou cancelados.
- **Lançamentos compactos:** cada entrada exibe ícone da forma, descrição, valor líquido e ações. Cancelados aparecem esmaecidos com risco.
- **Maquininhas e recorrências:** painéis recolhíveis na própria tela, sem página separada. Apenas gestor os vê.
- **Atrasos:** painel recolhível que lista lançamentos atrasados de outros meses.
- **Desktop:** layout de duas colunas (formulário à esquerda, lançamentos à direita).

Para retirar um lançamento da lista, cancele-o primeiro e selecione **Excluir**. A exclusão é lógica: o histórico, a data e o usuário responsável são preservados para auditoria. Ocorrências recorrentes excluídas não são recriadas e não alteram as demais ocorrências.

Na tela **Receitas**, escolha a data, a forma de pagamento e a situação:
**Recebida** ou **A receber**. Em cartão, informe a maquininha; a taxa fica
registrada no lançamento. Valores pendentes não entram nos totais recebidos,
no planejamento ou nas projeções.

Quando os valores entrarem, use **Confirmar receitas do dia** para confirmar
em conjunto todos os lançamentos pendentes daquela data. Os totais usam a
data informada no lançamento, mesmo que a confirmação aconteça depois.

O gestor pode criar receitas mensais, semanais ou parceladas no mesmo
formulário, escolhendo **A receber** e informando uma observação. O valor
informado é o de cada parcela. Previsões antigas sem forma de pagamento
precisam ter essa informação completada antes da confirmação conjunta.
O histórico e as séries anteriores permanecem acessíveis.

## Backup e restauração do PostgreSQL

Use `pg_dump` com credencial de administração e armazene o backup
criptografado fora do diretório da aplicação. Teste a restauração com
`pg_restore` em um banco isolado; não restaure sobre o banco de uso sem
planejamento e autorização. Para o Neon, consulte também os recursos de
backup e recuperação disponíveis no plano contratado. Configure uma rotina
de backups e teste a restauração periodicamente.

## PWA (aplicativo instalável)

O sistema pode ser instalado como PWA em navegadores compatíveis e exige
HTTPS (ou localhost para desenvolvimento).

- No Android, abra o sistema no Chrome e use o menu **Instalar aplicativo**
  ou **Adicionar à tela inicial**, conforme a opção disponível no navegador.
- No iPhone, abra o sistema no Safari, toque em **Compartilhar** e depois
  em **Adicionar à Tela de Início**.

O Service Worker é servido em `/service-worker.js` e armazena em cache apenas
uma página pública de aviso de indisponibilidade; páginas autenticadas e dados
financeiros não são armazenados por ele. Se a conexão falhar após o envio de
uma operação, confira o histórico antes de tentar novamente, pois ela pode
ter sido registrada no servidor mesmo sem confirmação na tela. Não há
sincronização offline de transações.

## Gráficos e visualização de dados

O Apache ECharts é o padrão para gráficos do projeto. O arquivo compilado
6.1.0 e seus avisos de licença estão em `static/js/vendor/echarts/`; não
são necessários Node.js, npm ou CDN para usá-lo. A visão anual carrega a
biblioteca apenas quando necessária. O comparativo de faturamento e gastos
usa barras verticais agrupadas; os gráficos de planejado versus realizado
usam barras horizontais agrupadas.

Os cálculos financeiros permanecem no Django. Meses pendentes não são
tratados como zero; meses parciais são identificados. As tabelas de valores
exatos ficam ocultas visualmente e disponíveis para leitores de tela; se a
biblioteca não carregar, o gráfico SVG original continua disponível. Ao adicionar gráficos, escolha
a visualização adequada aos dados, preserve as definições dos indicadores,
a acessibilidade e o isolamento entre empresas.

## Sistema visual (interface)

A identidade visual é definida por tokens CSS e reutilizada por todas as telas:

- `static/css/tokens.css`: cores (marca, entrada/saída, texto, bordas), raios
  e sombras (`--c-*`, `--radius*`, `--shadow*`). Para mudar a aparência do
  sistema, altere os tokens aqui, não os valores nos CSS de cada tela.
- `static/css/app.css`: base global, estilo dos alertas (mensagens do Django)
  e ajustes de toque para celular.
- `static/css/nav.css`: menu lateral e barra inferior.
- `static/css/inventory/bulk.css`: componentes compartilhados com prefixo
  `bk-` (cabeçalho de página, cartões, botões, campos, listas e selos). Telas
  novas devem reutilizá-los em vez de criar estilos próprios.
- `static/css/people.css` (prefixo `pe-`), `sales/sales.css` (`sl-`) e
  `auth.css` (`au-`): complementos de Clientes/Fiados, Comandas e Login.
- Telas com JavaScript próprio (Receitas, Planejamento, Projeção, formulários
  de Contas a pagar) mantêm seus CSS, já alinhados aos tokens.

As mensagens do Django usam `MESSAGE_TAGS` (`error` vira `danger`) para que
os erros apareçam estilizados.

Ícones do PWA (`static/icons/icon-180.png`, `icon-192.png`, `icon-512.png`)
devem ter exatamente as dimensões do nome; o teste `test_mobile_pwa` valida
isso. Para regenerá-los, redimensione `static/icons/logo-original.png`.

O tanque legado por id (`/estoque/tanques/<id>/...`) foi removido: a gestão da
Pinga é feita somente na tela **Estoque bruto**.

## Estrutura do projeto

```
config/            Configurações do projeto Django (settings, urls)
apps/
    core/           Modelos e constantes compartilhadas
    businesses/     Empresas (Business) e isolamento por usuário
    customers/      Clientes (apenas cadastro)
    receivables/    Fiados: lançamentos, recebimentos, saldos e histórico
    payables/       Contas a pagar e pagamentos
    revenues/       Receitas diárias (bruto, taxa, líquido) e maquininhas
    inventory/      Produtos, estoque por movimentos, tanque e engarrafamento
    sales/          Comandas (itens, pagamentos e fechamento gerando Receitas)
    planning/       Planejamento financeiro mensal
    projection/     Projeção mensal de receitas e gastos
    reports/        Relatório financeiro e operacional (somente leitura)
    cards/          Cartões de crédito, faturas (ligadas a Contas a pagar) e compras
templates/          Templates HTML (Bootstrap 5)
static/             CSS, JS e arquivos do PWA
```

## Limitações conhecidas do MVP

- **Receitas** (menu Receitas): apenas lançamentos recebidos e não cancelados
  representam dinheiro que entrou. Cada lançamento guarda valor bruto, taxa
  (%) e valor líquido. Cartão
  exige uma maquininha cadastrada (taxa de débito e de crédito distintas,
  sem parcelamento); Pix e dinheiro não têm taxa. A taxa é gravada no
  momento do lançamento: alterar a maquininha depois não muda lançamentos
  antigos. Correções são feitas por cancelamento (o histórico é mantido).
  Não há abertura, conferência nem fechamento de caixa: qualquer data pode
  ser lançada. Vendas por comandas e controle de estoque (módulos Comandas e
  Produtos) geram Receitas e seguem as regras descritas acima.
- **Clientes** (`/clientes/`) e **Fiados** (`/fiados/`) são menus separados:
  Clientes guarda só o cadastro (nome, telefone, limite, situação); Fiados
  traz os saldos, a conta de cada cliente, o lançamento e o recebimento.
  Ambos são restritos ao dono.
- **Clientes e Fiados (telas):** Clientes mostra o cadastro em cartões, sem
  atalho nem saldo de fiado. Fiados mostra o total em destaque, os saldos
  por cliente, a conta de cada cliente (lançar, receber e histórico) e o
  lançamento rápido, sempre com os valores visíveis.
- **Navegação:** menu lateral escuro, agrupado em Operação (Receitas,
  Comandas), Pessoas (Fiados, Clientes), Estoque (Estoque, Produtos) e
  Finanças (Contas a pagar, Planejamento, Projeção), com a página atual
  destacada. No computador a barra fica fixa e pode ser recolhida para só
  ícones (a preferência fica salva no navegador). No celular o menu abre como
  gaveta lateral pelo botão Menu, e há uma barra inferior com Receitas,
  Comandas, Fiados, Contas e Menu. O Operador vê apenas Receitas, Comandas
  e Engarrafar.
- **Fiado** é apenas controle de dívida: é lançado direto no cliente
  (data, valor e descrição). Receber um pagamento de fiado abate a dívida
  (do mais antigo ao mais novo), mas **não gera receita**; para contar
  como entrada de dinheiro, lance o valor em Receitas.
- Em Planejamento, é possível alternar entre as visões diária, semanal e
  anual. As semanas vão de segunda a domingo e incluem somente os dias do
  mês selecionado. A visão anual apresenta gráficos dos 12 meses. O
  realizado de receita é o valor **líquido** das Receitas lançadas (dias
  futuros ficam pendentes; dias passados sem lançamento valem zero). Os
  gastos são agrupados pela data prevista da conta, inclusive para
  pagamentos já registrados com data prevista futura. O resultado exibido
  é a diferença entre receita líquida e gastos, não uma demonstração
  contábil de lucro.
- O limite de fiado no cadastro de clientes é opcional e informativo:
  ultrapassá-lo gera um aviso, mas não bloqueia o lançamento. O total de
  fiados da lista considera apenas recebíveis em aberto, incluindo
  clientes inativos, independentemente da pesquisa. Os valores de Fiados
  ficam sempre visíveis (a opção de ocultar valores foi removida).
- Não há sincronização offline: todas as operações financeiras exigem conexão.
- O MVP trabalha com um usuário por empresa (estrutura preparada para evoluir
  para múltiplos usuários por empresa no futuro).
- A instalação do PWA depende do navegador e deve ser validada em dispositivos
  Android e iOS; as opções e a experiência podem variar.
- Como não há mais fechamento de dia, receitas e pagamentos podem ser
  lançados ou cancelados em qualquer data; a proteção contra alterações
  em datas passadas deixou de existir (decisão do usuário).
- O módulo de IA (Gemini) foi removido; a migração `core.0004` apaga suas
  tabelas do banco.
- Há uma única credencial de banco (`DATABASE_URL`), sem separação entre
  papel da aplicação e administração.
