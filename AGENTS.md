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
- **Inteligência artificial:** API do Google Gemini.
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
        planning/
        ai_assistant/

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
por decisão do usuário, o sistema deixou de ter vendas, comandas, cadastro de
produtos e o módulo Caixa (abertura, conferência e fechamento). No lugar,
existe o módulo **Receitas** (`apps/revenues`).

**Receita** é o único registro de dinheiro que efetivamente entrou no negócio.
Cada lançamento tem data, forma de recebimento (dinheiro, Pix, cartão de
débito ou cartão de crédito), valor bruto, taxa aplicada (%), valor da taxa
e valor líquido (bruto menos taxa).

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
- Apenas o que for lançado em Receitas conta como dinheiro que entrou.
- O grupo "Operador" pode lançar receitas, mas não cancelá-las nem gerenciar
  maquininhas.

## 8. Vendas, comandas e produtos (removidos)

Vendas, comandas e o cadastro de produtos foram removidos do sistema por
decisão do usuário. Não reintroduzir sem autorização explícita.

## 9. Clientes e fiado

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

- **Receita bruta:** valor pago pelos clientes, lançado em Receitas.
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

O realizado de receita é o valor **líquido** das Receitas ativas. Os valores realizados devem ser calculados a partir dos registros reais. Não duplicar transações para preencher o planejamento.

Criar restrições para evitar duplicidade de planejamento por empresa, data e indicador.

## 13. Fechamento diário (removido)

O fechamento diário, a abertura de caixa e a conferência de caixa físico foram
removidos por decisão do usuário. Receitas e demais lançamentos podem ser feitos
em qualquer data. Não reintroduzir sem autorização explícita.

## 14. Inteligência artificial com Gemini

Implementar análise financeira a partir de prompts gerados pelo sistema (para cópia manual) e, opcionalmente, chamada automática à API do Gemini, desativável por configuração.

A aplicação Django deve calcular previamente os indicadores e fornecer à IA apenas o contexto necessário para responder.

A IA não deve acessar diretamente o banco de dados, executar SQL arbitrário ou modificar registros financeiros.

Requisitos:

- API key configurada por variável de ambiente.
- Nunca incluir a chave no código versionado ou no JavaScript do navegador.
- Definir timeouts, tratamento de erros e limites de utilização.
- Tratar indisponibilidade da API sem impedir o funcionamento financeiro.
- Não prometer precisão de previsões ou aconselhamento financeiro profissional.
- Informar quando não houver dados suficientes.
- Não inventar indicadores nem apresentar estimativas como valores reais.
- Utilizar dados agregados e minimizar dados pessoais enviados à API.
- Não enviar nomes, telefones ou outras informações identificáveis sem necessidade e avaliação adequada de privacidade.

Durante o desenvolvimento, usar dados fictícios e testes controlados.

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
- Separar credenciais de aplicação e administração, com privilégios mínimos.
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
- Tratamento de falhas da API Gemini.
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
- Instruções para configurar a API Gemini.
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
