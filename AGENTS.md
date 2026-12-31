# AGENTS.md — Sistema de Controle Financeiro Empresarial

## 1. Objetivo do projeto

Desenvolver um sistema web de controle financeiro empresarial por assinatura, destinado principalmente a pequenos comerciantes, como bares, mercearias, padarias, lanchonetes e pequenos estabelecimentos.

O sistema deve ser simples de operar, confiável nos cálculos financeiros, responsivo para celulares e computadores e preparado para funcionar como PWA instalável.

A prioridade é entregar um MVP funcional, seguro e de fácil manutenção, sem complexidade arquitetural desnecessária.

## 2. Tecnologias obrigatórias

- **Backend:** Python + Django.
- **Interface:** Django Templates, HTML5 e CSS3.
- **Estilização:** Bootstrap 5.
- **Interatividade:** JavaScript puro, sem frameworks.
- **Banco de dados:** PostgreSQL.
- **Aplicativo instalável:** PWA com Web App Manifest e Service Worker.
- **Autenticação:** sistema nativo de autenticação do Django.
- **Testes:** testes automatizados do Django.

### Restrições tecnológicas

Não introduzir sem autorização:

- Spring Boot ou Java como backend.
- React, Next.js, Angular ou Vue.js.
- Django REST Framework ou API REST separada.
- MySQL ou MongoDB.
- Redis, Celery ou infraestrutura adicional desnecessária.
- Bibliotecas pagas ou serviços obrigatórios com custo recorrente.

Não criar uma arquitetura de microsserviços. Manter o sistema como uma aplicação Django modular.

Dependências adicionais só devem ser incluídas quando houver necessidade real e justificativa.

## 3. Princípios de desenvolvimento

1. Priorizar simplicidade, legibilidade e manutenção.
2. Implementar regras de negócio no backend, nunca apenas na interface.
3. Utilizar componentes e templates reutilizáveis.
4. Evitar duplicação de código e cálculos financeiros.
5. Não criar funcionalidades que não tenham relação com os requisitos.
6. Não deixar botões, formulários ou links sem funcionamento.
7. Não utilizar dados fictícios como se fossem dados reais em produção.
8. Não substituir funcionalidades existentes sem verificar seus impactos.
9. Executar testes e verificações após cada etapa relevante.
10. Documentar decisões técnicas importantes.

Antes de modificar o projeto, verificar a estrutura, as dependências, os arquivos existentes e o estado atual da implementação.

## 4. Arquitetura sugerida

Organizar o projeto em aplicativos Django por domínio, evitando a concentração de todas as regras em um único arquivo.

Estrutura de referência:

    config/
        settings.py
        urls.py
        wsgi.py
        asgi.py

    apps/
        core/
        businesses/
        customers/
        receivables/
        payables/
        revenues/
        inventory/
        sales/
        planning/
        projection/

    templates/
        base.html
        components/
        registration/

    static/
        css/
        js/
        icons/
        pwa/

    manage.py
    requirements.txt
    .env.example
    .gitignore
    README.md

A estrutura pode ser ajustada à medida que o projeto evoluir, desde que permaneça modular e coerente.

Não criar aplicativos vazios apenas para seguir o exemplo. Criar cada módulo quando ele for necessário.

## 5. Usuários e isolamento empresarial

O MVP deve trabalhar com uma conta de usuário por empresa.

Criar um modelo Business para representar cada estabelecimento e relacionar o usuário autenticado à sua empresa por meio de um relacionamento explícito e obrigatório.

Regras:

- Todo registro financeiro deve pertencer a uma empresa.
- Toda consulta e alteração deve respeitar a empresa do usuário autenticado.
- Nunca confiar em um business_id enviado pelo navegador para definir o acesso.
- Obter a empresa autorizada a partir do usuário autenticado.
- Validar a propriedade dos objetos em todas as operações.
- Impedir acesso cruzado entre empresas, inclusive por alteração de IDs na URL.
- Não permitir que um usuário sem empresa vinculada acesse dados financeiros.

O sistema deve permitir evolução futura para múltiplos usuários por empresa, mas isso não é requisito do MVP.

## 6. Regras monetárias e datas

- Utilizar DecimalField para valores monetários, nunca float.
- Padrão de precisão monetária: max_digits=12 e decimal_places=2, ajustável somente com justificativa.
- Utilizar transações atômicas nas operações financeiras compostas.
- Armazenar datas e horários de forma consistente, utilizando os recursos de fuso horário do Django.
- Apresentar datas no formato brasileiro e valores em reais.
- Validar valores negativos, nulos e limites de precisão.
- Definir regras claras para arredondamento e evitar divergências entre cálculos.

## 7. Receitas e maquininhas

**Atualização de decisão (substitui as antigas regras de Vendas, Comandas, Caixa e Produtos):**
por decisão do usuário, o sistema deixou de ter o módulo Caixa (abertura,
conferência e fechamento). No lugar, existe o módulo **Receitas**
(`apps/revenues`). Posteriormente, por nova decisão do usuário, voltaram
produtos/estoque (`apps/inventory`) e comandas (`apps/sales`), conforme a
seção 8; toda venda é registrada como Receita.

**Receita** pode ser registrada como recebida ou a receber. Somente receitas
recebidas e não canceladas representam dinheiro que entrou. Cada lançamento
tem data, forma de recebimento (dinheiro, Pix, cartão de débito ou crédito),
valor bruto, taxa aplicada (%), valor da taxa e valor líquido (bruto menos taxa).
Os totais utilizam a data informada no lançamento, inclusive quando a confirmação
ocorre posteriormente.

**Maquininha** (`CardMachine`) é cadastrada uma vez, por empresa, com taxa
percentual de débito e de crédito distintas. Não há taxa para crédito
parcelado. Dinheiro e Pix não usam maquininha nem têm taxa.

Regras obrigatórias:

- Cartão exige maquininha ativa da mesma empresa do usuário.
- A taxa é copiada da maquininha no momento do lançamento e gravada na
  receita; alterar a maquininha nunca altera lançamentos antigos.
- A taxa é calculada em porcentagem, com arredondamento "meio para cima"
  em centavos, no backend.
- Valor bruto deve ser maior que zero; valor líquido também.
- Correções são feitas por **cancelamento** (preserva histórico, não pode
  ser repetido). Receitas canceladas não entram em nenhum total.
- Qualquer data pode ser lançada (não há fechamento de dia).
- Apenas receitas marcadas como recebidas contam como dinheiro que entrou.
- A confirmação reúne as receitas pendentes da data selecionada, sem solicitar
  novamente a forma de pagamento. Previsões antigas sem essa informação devem
  ser completadas antes da confirmação conjunta.
- O grupo "Operador" pode lançar receitas, mas não cancelá-las nem gerenciar
  maquininhas.

## 8. Produtos, estoque e comandas

**Decisão do usuário (reintrodução autorizada):** o sistema passa a ter
controle de estoque (`apps/inventory`) e vendas por comandas (`apps/sales`).
Descontos e taxa de serviço NÃO fazem parte desta versão.

Regras obrigatórias:

- A venda é apenas a origem detalhada da Receita. O dinheiro continua sendo
  contado somente em `Revenue`. Cada pagamento de uma comanda fechada gera uma
  Receita por `create_revenue` (maquininha, taxa e arredondamento já existentes).
- **Decisão do usuário:** toda comanda pertence a um **cliente cadastrado**
  (ativo e da mesma empresa); não é possível abrir comanda sem cliente. O
  cliente é escolhido digitando/pesquisando o nome em uma caixa de texto e o
  vínculo é validado no backend (`open_tab`). Não há campo de observação
  na abertura. Comandas antigas sem cliente continuam consultáveis.
- A comanda pode ser paga com mais de uma forma de pagamento; a soma dos
  pagamentos deve ser igual ao total da comanda.
- Todo produto controla estoque. O estoque é o saldo dos movimentos
  (`StockMovement`, nunca editados nem apagados). Entradas, ajustes, perdas,
  saídas por venda e estornos são movimentos.
- **Decisão do usuário:** a tela de movimentações do produto não tem
  formulário de registro manual (o estoque entra por Engarrafar). Entradas,
  perdas e ajustes manuais existentes podem ser
  **desfeitos** nessa tela, apenas pelo dono. O
  desfazer cria um movimento de estorno (`kind='undo'`, sinal oposto) ligado ao
  original por `reverses`, em transação, sem apagar nem editar nada. Cada
  movimento só pode ser desfeito uma vez, e estornos, vendas e engarrafamentos
  não são desfeitos por essa via (usam a comanda ou o desfazer do
  engarrafamento).
- A baixa do estoque ocorre quando o item é lançado na comanda aberta.
  Remover item ou cancelar a comanda gera movimento de estorno. Estoque
  insuficiente **bloqueia** o lançamento do item (não existe estoque negativo);
  a mensagem informa o saldo disponível.
- Preço, nome e custo do produto são copiados para o item no momento do
  lançamento; alterar o produto nunca altera vendas antigas.
- Fiado continua apenas como controle (seção 9): a comanda não cria fiado
  nem o paga.
- Receitas originadas de comanda não podem ser editadas nem canceladas pela
  tela de Receitas; a correção é o cancelamento da comanda, que cancela as
  receitas e estorna o estoque.
- O grupo "Operador" pode abrir comandas, lançar e remover itens e fechar a
  comanda. Cancelar comandas, gerenciar produtos e ajustar estoque são
  permitidos apenas ao dono.
- O estoque inicial é cadastrado manualmente (sem importação por planilha).

### Tanque (estoque a granel) e engarrafamento

**Decisão do usuário:** além do estoque de venda, existe o estoque a granel
("tanque"), sempre em **litros** e apenas para líquidos.

- O tanque (`BulkStock`) tem saldo calculado por movimentos imutáveis
  (`BulkMovement`): entrada, perda, ajuste, engarrafamento e estorno de
  engarrafamento. Nunca é vendido direto nem aparece nas comandas.
- **Decisão do usuário:** todo produto é Pinga engarrafada. O cadastro de
  produto tem apenas **nome**, **volume de 1 unidade** (mL ou L, convertido e
  gravado em litros, obrigatório) e **preço de venda**. O backend liga o
  produto à Pinga da empresa (criando-a se não existir), fixa a unidade "un" e
  nunca aceita tanque, unidade ou empresa vindos do navegador. Não há estoque
  mínimo nem alerta de estoque baixo. Não existem produtos comuns.
- Produtos e tanques que não sejam a Pinga foram removidos por decisão do
  usuário, pelo comando `remover_produtos_nao_pinga` (simula por padrão; só
  apaga com `--confirmar`, em uma transação, sem tocar nas Receitas).
- **Engarrafar** (`Bottling`) é atômico: abate `unidades × volume` litros do
  tanque e soma as unidades ao estoque de venda. Se o tanque não tem litros
  suficientes, a operação é **bloqueada** (assim como a venda sem estoque).
- Perda no engarrafamento não é registrada na operação: usa-se a perda do
  tanque, separada.
- Desfazer o engarrafamento gera movimentos de estorno (litros voltam ao
  tanque, unidades saem do estoque de venda), sem apagar nada, e só é permitido
  ao dono e se o estoque de venda ainda cobrir as unidades (não vendidas).
- A venda em comanda baixa somente o estoque de venda, nunca o tanque.
- Não há cadastro prévio de tanque nem escolha do líquido: a **entrada de
  mercadoria** informa apenas os litros, o valor pago e o frete, e vai sempre
  para o líquido **"Pinga"** (nome fixo no backend, nunca vindo do navegador).
  A Pinga é criada automaticamente na primeira entrada e as seguintes somam
  ao saldo dela. A tela de estoque bruto reúne saldo, registro de movimentos e
  histórico; saldos e produtos de registros antigos de outros líquidos são
  preservados separadamente, sem transferência automática.
- A entrada no tanque pode registrar, opcionalmente, o **valor da compra** e o
  **frete** (R$). O custo total é compra + frete e o custo por litro é o total
  dividido pelos litros da entrada. Compra e frete só existem em entradas, não
  podem ser negativos e ficam preservados no histórico imutável.
- O custo da unidade não é calculado a partir do tanque; continua informado
  manualmente no produto.
- Permissões: engarrafar é permitido ao dono e ao Operador; entrada de
  mercadoria, perda, ajuste e desfazer engarrafamento, apenas ao dono.

## 9. Clientes e fiado

**Decisão do usuário:** são dois menus separados. **Clientes**
(`apps/customers`, `/clientes/`) contém apenas o cadastro (listar, criar,
editar). **Fiados** (`apps/receivables`, `/fiados/`) contém os lançamentos,
recebimentos, saldos e histórico, e é o lugar do atalho "Fiado" do celular.
Ambos são restritos ao dono (o Operador recebe 403). A tela de Clientes não
mostra saldos nem atalho para fiado, e em Fiados os valores ficam sempre
visíveis (a opção de ocultar valores foi removida por decisão do usuário).

Cadastrar clientes com:

- Nome obrigatório.
- Telefone opcional.
- Observações opcionais.
- Situação ativa ou inativa.

**Fiado** é apenas **controle** do que o cliente deve. É lançado diretamente
no cliente (data, valor e descrição), sem venda de origem. Permitir consultar:

- Saldo em aberto.
- Histórico de dívidas.
- Pagamentos parciais e totais.
- Saldo restante após cada pagamento.

Regras:

- Receber um pagamento de fiado abate a dívida (do mais antigo para o mais
  novo), mas **não gera receita automaticamente**. Para contar como entrada
  de dinheiro, o valor deve ser lançado em Receitas, evitando contagem dupla.
- Não permitir receber valor superior ao saldo devedor.
- Não permitir lançar fiado para cliente inativo ou de outra empresa.
- O limite de fiado do cliente é informativo: ultrapassá-lo gera aviso, mas
  não bloqueia o lançamento.

## 10. Contas a pagar

Permitir cadastrar contas a pagar com:

- Descrição.
- Fornecedor opcional.
- Valor original.
- Data de vencimento.
- Situação.
- Histórico de pagamentos.

Permitir pagamento parcial ou integral.

A criação de uma conta a pagar não representa saída de caixa. A saída ocorre quando um pagamento é efetivamente registrado.

O sistema deve distinguir contas pendentes, vencidas e pagas.

Pagamentos devem preservar histórico, data e usuário responsável.

## 11. Indicadores financeiros

Apresentar indicadores de:

- Receitas (bruto, taxas e líquido) por dia, mês e forma de recebimento.
- Despesas efetivamente pagas.
- Valores pendentes de clientes (fiado).
- Contas a pagar em aberto.

Definir claramente cada indicador:

- **Receita bruta:** valor recebido dos clientes, lançado em Receitas.
- **Taxas:** desconto das maquininhas, gravado em cada receita.
- **Receita líquida:** bruto menos taxas; é o valor usado no Planejamento e nas análises.
- **Despesas pagas:** pagamentos de despesas efetivamente realizados no período.
- **Fiado:** valores a receber, apenas controle; não é dinheiro disponível nem receita.
- **Contas a pagar:** compromissos financeiros, não necessariamente despesas já pagas.

Não somar a mesma movimentação por tabelas diferentes.

Utilizar os registros de origem para calcular os indicadores. Não criar movimentações duplicadas para receitas ou pagamentos já representados em seus respectivos modelos.

Receitas canceladas e pagamentos cancelados são considerados nos indicadores sem apagar o histórico original.

## 12. Planejamento financeiro

Permitir selecionar ano e mês e planejar dois indicadores separadamente:

- Receita líquida (meta de dinheiro que entra, após taxas).
- Despesas pagas.

O usuário poderá informar um valor-base para cada dia da semana.

O sistema deverá aplicar esse valor a todas as ocorrências daquele dia da semana no mês selecionado, respeitando o calendário real.

Permitir:

- Alterar a previsão de uma data sem modificar as demais.
- Copiar o planejamento do mês anterior.
- Editar o novo mês independentemente do anterior.
- Comparar planejado e realizado.
- Exibir diferença absoluta e percentual quando o cálculo for válido.
- Marcar dias futuros como pendentes, evitando apresentar zero como resultado definitivo. Dias até hoje sem receita lançada valem zero.

O realizado de receita é o valor **líquido** das Receitas recebidas e não canceladas. Os valores realizados devem ser calculados a partir dos registros reais. Não duplicar transações para preencher o planejamento.

Criar restrições para evitar duplicidade de planejamento por empresa, data e indicador.

## 12.1 Relatório

**Decisão do usuário:** o módulo `apps/reports` (rota `/relatorio/`, menu
Estoque > Relatório, somente dono) é um relatório de leitura do período, sem
modelos próprios. **O fiado não entra no relatório.**

- Compras e investimento vêm das entradas do tanque (compra + frete). O custo
  médio por litro é a média ponderada das entradas com valor informado até o
  fim do período; entradas sem valor ficam fora e geram aviso.
- Vendas vêm das comandas **fechadas** (abertas e canceladas não contam). Os
  litros usam o volume gravado em cada item (`TabItem.unit_volume`), nunca o
  volume atual do produto.
- Custo da mercadoria vendida = litros vendidos × custo médio por litro. Sem
  custo médio, lucro e resultado não são calculados (nunca exibir zero).
- Recebimentos e contas reutilizam os serviços de Receitas e Contas a pagar;
  não duplicar cálculos nem somar a mesma movimentação por tabelas diferentes.

## 12.2 Cartões de crédito

**Decisão do usuário:** o módulo `apps/cards` (rota `/cartoes/`, menu
Finanças > Cartões, somente dono) cadastra cartões com dia de vencimento e
permite lançar compras em cada fatura mensal.

- Cada fatura (`CardInvoice`, cartão + vencimento) tem uma conta a pagar
  (`Payable`) ligada, criada na primeira compra. É essa conta que aparece em
  Contas a pagar e, quando paga, nos gastos. Planejamento, Projeção e
  Relatório continuam lendo apenas `Payable`; nunca somar `CardPurchase` nos
  indicadores (evita contagem dupla).
- O valor da conta é sempre recalculado das compras ativas. A conta da fatura
  não pode ser editada nem excluída em Contas a pagar; só paga ou reaberta.
- Compras removidas preservam o histórico (`removed_at`). Fatura paga não
  aceita compras nem remoções até ser reaberta. Sem compras ativas, a conta
  fica cancelada.
- Não há parcelamento de compra nem data de corte nesta versão.

## 13. Fechamento diário (removido)

O fechamento diário, a abertura de caixa e a conferência de caixa físico foram
removidos por decisão do usuário. Receitas e demais lançamentos podem ser feitos
em qualquer data. Não reintroduzir sem autorização explícita.

## 14. Inteligência artificial (removida) e Projeção

Por decisão do usuário, toda a integração com IA (Google Gemini, prompts e
registro de interações) foi removida. Não reintroduzir sem autorização
explícita.

O módulo **Projeção** (`apps/projection`, rota `/projecao/`) permanece: estima
receita líquida e gastos pagos por dia com base no histórico da empresa. Não
promete precisão, informa quando não há dados suficientes, não apresenta
estimativas como valores reais e não envia dados a serviços externos.

## 15. PWA e proteção de dados

Implementar:

- Web App Manifest.
- Ícones apropriados.
- Service Worker.
- Experiência instalável em navegadores compatíveis.
- Layout responsivo para celular e computador.

A primeira versão deve exigir conexão para registrar e confirmar operações financeiras. Não implementar sincronização offline de transações neste MVP.

O Service Worker não deve armazenar em cache páginas autenticadas, respostas financeiras privadas ou dados pessoais de forma que possam ser acessados após logout.

O cache deve priorizar arquivos estáticos públicos. Revisar o comportamento de logout e expiração da sessão.

## 16. Segurança

- Utilizar proteção CSRF do Django.
- Validar dados no servidor.
- Utilizar consultas do ORM em vez de SQL concatenado.
- Proteger operações por autenticação e autorização.
- Evitar exposição de dados sensíveis em logs e mensagens de erro.
- Configurar corretamente variáveis de ambiente.
- Não versionar `.env`, banco de produção, segredos ou arquivos de backup.
- Utilizar `DEBUG=False` em produção.
- Configurar `ALLOWED_HOSTS`, cookies seguros e HTTPS conforme o ambiente de produção.
- Preservar histórico de operações financeiras.
- Preferir cancelamentos e estornos auditáveis em vez de exclusões silenciosas.
- Usar `transaction.atomic()` em operações financeiras compostas.
- Implementar verificações de integridade no backend e, quando apropriado, no banco de dados.

## 17. PostgreSQL, persistência e backup

PostgreSQL é o banco escolhido, conforme decisão do usuário.

O banco atualmente configurado é de desenvolvimento e seus dados são
descartáveis, conforme confirmado pelo usuário. Não volte a solicitar essa
confirmação para atividades de desenvolvimento nesse banco. Ainda assim,
verifique o destino antes de operações destrutivas, preserve o isolamento
entre empresas e não estenda essa autorização a outros ambientes ou a dados
de produção. Quando houver dúvida sobre o destino, confirme antes de agir.

- Utilizar armazenamento persistente em produção.
- Documentar e testar backup consistente e restauração em ambiente isolado.
- Há uma única credencial de banco (`DATABASE_URL`), por decisão do usuário:
  não há separação entre papel da aplicação e administração, nem RLS.
- Evitar operações demoradas dentro de transações.
- Tratar concorrência, bloqueios e erros de conexão.

Não migrar para outro banco sem autorização.

## 18. Testes obrigatórios

Criar testes para, no mínimo:

- Isolamento de dados entre empresas.
- Autenticação e autorização.
- Lançamento de receitas e cálculo de taxa (bruto, taxa, líquido).
- Taxas distintas de débito e crédito e preservação da taxa da época.
- Rejeição de cartão sem maquininha ou com maquininha de outra empresa.
- Cancelamento de receita sem repetição e exclusão dos totais.
- Fiado lançado direto, pagamentos parciais e totais sem gerar receita.
- Rejeição de pagamento superior ao saldo devido.
- Pagamento parcial e integral de contas a pagar.
- Planejamento por dia da semana e calendário real.
- Sobrescrita de previsão diária.
- Estoque por movimentos (entrada, ajuste, perda, saída por venda e estorno).
- Comanda: itens com preço copiado, estoque baixado ao lançar o item, bloqueio
  de item sem estoque suficiente, pagamento dividido e soma igual ao total.
- Fechamento de comanda gerando Receitas e cancelamento estornando estoque e
  cancelando as Receitas.
- Proteção de Receitas de comanda contra edição/cancelamento direto.
- Permissões do Operador em produtos, estoque e comandas.
- Tanque e engarrafamento: bloqueio por falta de litros, conversão mL/L,
  estorno, permissões e isolamento entre empresas.
- Proteção CSRF e validação de permissões.

Não considerar uma funcionalidade concluída apenas porque sua tela foi criada.

## 19. Documentação e entrega

Manter atualizados:

- README.md com instalação, execução e configuração.
- `.env.example` sem segredos reais.
- `requirements.txt`.
- Migrações do Django.
- Instruções para criar o usuário administrador.
- Instruções de backup e restauração.
- Instruções para executar os testes.
- Limitações conhecidas do MVP.

## 20. Regra final para o agente

Antes de implementar qualquer funcionalidade:

1. Ler este arquivo e os requisitos relacionados.
2. Inspecionar o código existente.
3. Identificar impactos sobre os fluxos financeiros.
4. Implementar a regra de negócio no backend.
5. Criar ou atualizar os testes.
6. Executar verificações relevantes.
7. Corrigir os erros encontrados.
8. Informar o que foi implementado, o que foi testado e o que permanece pendente.

Nunca afirmar que testes passaram sem executá-los.

Em caso de conflito entre uma alteração solicitada e as regras de integridade financeira ou segurança, explicar o conflito e propor uma implementação segura.

Não alterar as tecnologias ou decisões centrais do projeto sem autorização explícita.
