# Torre da Jornada · Emana Pay

Painel analítico completo sobre a jornada de crédito do Emana Pay, da aquisição ao churn, com segmentação por maturidade do cliente, forecast estatístico e um agente de IA para recomendação e personalização de estratégias de retenção por estágio.

[![Python](https://img.shields.io/badge/python-3.12-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![DuckDB](https://img.shields.io/badge/DuckDB-1.1-FFF000?logo=duckdb&logoColor=black)](https://duckdb.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/daniell-santana/emana-pay-torre-credito)

---

## Índice

- [Sobre o projeto](#sobre-o-projeto)
- [Por que este projeto importa](#por-que-este-projeto-importa)
- [Funcionalidades](#funcionalidades)
- [Arquitetura](#arquitetura)
- [Stack técnica](#stack-técnica)
- [Como rodar localmente](#como-rodar-localmente)
- [Deploy em produção](#deploy-em-produção)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Sobre os dados](#sobre-os-dados)
- [O agente de IA e seus limites de segurança](#o-agente-de-ia-e-seus-limites-de-segurança)
- [Decisões de engenharia](#decisões-de-engenharia)
- [Como adaptar para outro contexto](#como-adaptar-para-outro-contexto)
- [Roadmap](#roadmap)
- [Contribuindo](#contribuindo)

---

## Sobre o projeto

O Emana Pay é a fintech de crédito e meios de pagamento voltada às Consultoras de Beleza Natura e Avon. Este projeto simula, do zero, o ecossistema de dados por trás de um produto como esse: uma base sintética com jornada individual de cada consultora (convite, cadastro, ativação, uso de crédito, churn), um data warehouse em formato estrela, uma camada semântica governada e um painel web interativo que une três visões que normalmente vivem em times separados: aquisição, crédito e risco, e retenção.

O painel responde perguntas de negócio concretas, não apenas mostra gráficos:

- Qual política de crédito gera mais valor quando o efeito no negócio principal é considerado, e não só o resultado isolado da carteira.
- Em que estágio da jornada a conversão trava, e o que fazer em cada estágio.
- Existe um sinal que aparece antes de uma cliente parar de usar o produto, e dá para agir antes disso acontecer.
- Como recomendar e priorizar ações de retenção de forma personalizada, com um agente de IA supervisionado por um humano em cada envio.

## Por que este projeto importa

Empresas de crédito, assinatura ou qualquer modelo de receita recorrente enfrentam o mesmo problema estrutural: dados de aquisição, produto e risco costumam viver em painéis separados, cada um otimizando sua própria métrica sem visibilidade do efeito cruzado. Um exemplo comum é a área de risco reduzir a inadimplência cortando limite de crédito de um segmento que, na verdade, é o que mais gera receita para o negócio principal.

Este projeto é uma referência de como resolver isso com um design de dados consistente: um Book de Métricas versionado como única fonte de verdade, indicadores desenhados por estágio da jornada em vez de um funil genérico, e uma segmentação por maturidade inspirada em programas de fidelidade, em que cada tier de cliente tem indicadores de processo e ações recomendadas próprias.

Também serve como referência prática de como incorporar um agente de IA em um fluxo de negócio real, com aprovação humana obrigatória antes de qualquer ação externa, dados minimizados antes de chegar ao modelo e um modo de funcionamento determinístico quando não há chave de API configurada.

Todo o código é aberto para ser lido, adaptado e reaproveitado.

## Funcionalidades

**Jornada e segmentação**
- Simulação de jornada individual por cliente: convite, cadastro, ativação e churn, com modelo de sobrevivência variável por canal, faixa de risco e nível de plano.
- Tiers de maturidade (Bronze, Prata, Ouro, Platina) calculados sobre a base ativa, cada um com playbook próprio: indicadores de processo, indicador de resultado, ação recomendada e risco de ser ignorado.
- Timeline de maturidade e panorama completo da base, incluindo quem nunca converteu e quem já deu churn.

**Análise e forecast**
- Curva de retenção por cosseta de cadastro e mapa de calor de retenção mês a mês.
- Detecção de sinal antecedente de churn: queda de GMV medida nos meses anteriores à saída.
- Forecast com suavização exponencial dupla (Holt), implementado sem dependência externa, com banda de confiança e leitura em linguagem simples embaixo de cada gráfico.
- Simulador de política de crédito com decomposição do resultado econômico, comparando o efeito isolado na carteira com o efeito no negócio principal.

**Governança de dados**
- Book de Métricas versionado em YAML: cada indicador tem definição, dono, fonte, grão e SQL documentados.
- Camada semântica que recusa cruzamentos de dados que violem o grão de um indicador, com mensagem de erro explicativa.
- Exportação automática do mesmo Book de Métricas para dbt, Tableau e um contrato de requisitos para times de engenharia.
- Filtros parametrizados (nunca por concatenação de string) por período, região, UF, cidade, nível, canal, tier e faixa de volume de vendas.

**Agente de IA**
- Geração de diagnóstico e recomendação de retenção por segmento, com fila de aprovação humana.
- Bloqueio no servidor contra envio sem aprovação, não apenas na interface.
- Funciona com ou sem chave de API configurada.

## Arquitetura

```
Dados sintéticos (gerar_dados.py)
        │
        ▼
Star schema em DuckDB (warehouse.py)
        │
        ▼
Camada semântica (semantica.py + book_metricas.yml)
        │
        ├──► API REST (FastAPI)
        │        │
        │        ▼
        │    Painel web (SVG nativo, sem dependência de CDN)
        │
        └──► Exportação para dbt, Tableau e contrato de engenharia
```

O banco de dados é gerado no momento do build a partir de um gerador determinístico, não é versionado no repositório. Isso mantém o repositório leve e garante que qualquer pessoa que clone o projeto tenha exatamente os mesmos dados.

## Stack técnica

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.12 |
| Banco analítico | DuckDB |
| API | FastAPI + Uvicorn |
| Validação de dados | Pydantic |
| Geração de dados | Pandas, NumPy |
| Camada semântica | YAML |
| Agente de IA | API da OpenAI, com fallback determinístico |
| Front-end | HTML, CSS e JavaScript nativos, gráficos em SVG |
| Deploy | Render (Blueprint via `render.yaml`) |

Nenhuma dependência de frameworks de front-end ou de bibliotecas de gráficos externas: o painel roda offline a partir do próprio servidor FastAPI.

## Como rodar localmente

### Pré-requisitos

- Python 3.12 ou superior
- pip

### Linux ou macOS

```bash
git clone https://github.com/daniell-santana/emana-pay-torre-credito.git
cd emana-pay-torre-credito
./run.sh
```

O script cria o ambiente virtual, instala as dependências, gera a base de dados, roda a suíte de verificação do pipeline e sobe o servidor em `http://127.0.0.1:8000`.

### Windows

```powershell
git clone https://github.com/daniell-santana/emana-pay-torre-credito.git
cd emana-pay-torre-credito

python -m venv .venv
.venv\Scripts\activate

pip install -r requirements.txt

cd src
python warehouse.py
python verificar.py
uvicorn api:app --host 127.0.0.1 --port 8000
```

Depois de subir o servidor, abra `http://127.0.0.1:8000` no navegador.

### Habilitar o agente de IA com a OpenAI

Por padrão, o agente de IA funciona em modo determinístico, sem custo de API. Para usar a API da OpenAI, defina a variável de ambiente antes de subir o servidor:

```bash
export OPENAI_API_KEY=sk-...        # Linux / macOS
$env:OPENAI_API_KEY = "sk-..."      # Windows PowerShell
```

## Deploy em produção

O projeto inclui um Blueprint pronto para o [Render](https://render.com) (`render.yaml`), que define build, start e health check do serviço.

**Opção 1: botão de deploy**

Clique no botão "Deploy to Render" no topo deste README. O Render vai ler o `render.yaml` automaticamente e propor a criação do serviço.

**Opção 2: manual**

1. Crie uma conta no Render e conecte sua conta do GitHub.
2. No dashboard, clique em **New > Blueprint** e selecione este repositório.
3. Confirme o nome do serviço e clique em **Apply**.
4. Se for usar o agente de IA com a OpenAI, defina `OPENAI_API_KEY` na aba **Environment** do serviço após a criação.

O plano gratuito do Render coloca o serviço em modo de espera após períodos sem uso, o que pode causar uma demora de alguns segundos na primeira requisição depois de um tempo inativo. Isso é uma característica do plano, não um problema da aplicação.

## Estrutura do projeto

```
emana-pay-torre-credito/
├── render.yaml                  Blueprint de deploy do Render
├── run.sh                       Script de setup e execução local (Linux/macOS)
├── requirements.txt
├── metricas/
│   └── book_metricas.yml        Book de Métricas: definição, dono, grão e SQL de cada indicador
├── src/
│   ├── gerar_dados.py           Geração da base sintética e da jornada individual
│   ├── warehouse.py             Montagem do star schema e enriquecimento (tier, saúde, volume)
│   ├── semantica.py             Camada semântica: YAML vira SQL, com validação de grão
│   ├── filtros.py               Cláusulas SQL parametrizadas para os filtros do painel
│   ├── tiers.py                 Tiers de maturidade, timeline e playbooks por estágio
│   ├── analytics.py             Estudos de crédito e risco: safras, matriz, simulador de política
│   ├── jornada.py               Funil, retenção, perfil de churn e forecast
│   ├── agente_ia.py             Agente de diagnóstico com guardrails e fila de aprovação
│   ├── exportar_para_bi.py      Exportação do Book de Métricas para dbt, Tableau e engenharia
│   ├── verificar.py             Suíte de verificação do pipeline
│   └── api.py                   API FastAPI
├── web/
│   └── index.html               Painel (SVG nativo, sem dependência de CDN)
└── saida/                       Artefatos gerados por exportar_para_bi.py
```

## Sobre os dados

Todos os dados são sintéticos, gerados por `src/gerar_dados.py` a partir de uma semente determinística. As ordens de grandeza foram calibradas com informações publicamente divulgadas sobre o Emana Pay, mas nenhum número no painel corresponde a dados reais de clientes ou da operação da empresa. O objetivo do projeto é demonstrar um método de análise de jornada de crédito que pode ser aplicado a qualquer produto com dinâmica parecida, não reproduzir números reais.

## O agente de IA e seus limites de segurança

O agente (`src/agente_ia.py`) gera um diagnóstico e uma recomendação de ação a partir do perfil agregado de um segmento de clientes. O desenho segue um princípio simples: o agente propõe, um humano aprova, o sistema só age depois disso.

| Risco | Como é tratado |
|---|---|
| Vazamento de dado pessoal | Só números e categorias agregadas chegam ao modelo, nunca um registro individual |
| Agente com acesso de escrita | O modelo não executa código nem consulta o banco, apenas transforma um JSON em outro JSON |
| Injeção de instrução | O prompt de sistema é fixo no código; o único conteúdo variável é o contexto já agregado |
| Saída fora do formato esperado | Validação por schema (Pydantic); se a saída não for válida, o sistema usa um gerador determinístico |
| Promessa indevida em mensagem ao cliente | Validação rejeita rascunhos que contenham termos como "aprovado" ou "garantido" |
| Envio sem supervisão | O endpoint de envio recusa qualquer item sem aprovação humana registrada, com erro HTTP 403 |
| Uso indevido de API | Limite de chamadas por minuto e timeout curto na chamada externa |
| Falta de rastreabilidade | Toda geração, aprovação e envio fica registrada em um log de auditoria |

Não existe integração real de envio de mensagem (WhatsApp, e-mail ou similar). A ação de "enviar" registra em log o que seria enviado, para deixar claro o limite entre o que o projeto demonstra e o que uma integração de produção exigiria.

## Decisões de engenharia notáveis

Dois problemas reais foram encontrados e corrigidos durante o desenvolvimento, ambos por testes automatizados e não apenas por inspeção manual da interface:

- **Concorrência em conexão de banco compartilhada.** A API inicialmente reutilizava uma única conexão DuckDB entre requisições. Como o FastAPI executa endpoints síncronos em um pool de threads, requisições concorrentes corrompiam o estado de consulta e causavam erro 500 intermitente. A correção usa `connection.cursor()` para obter um cursor isolado por requisição, validada com 40 requisições concorrentes.
- **Divisão por zero em filtros combinados.** Ao combinar certos filtros, um segmento podia ficar com todos os valores em zero, gerando `NaN` na renderização de um gráfico. Corrigido com um valor mínimo de segurança em todo cálculo de escala.

## Como adaptar para outro contexto

O projeto foi desenhado para ser reaproveitado além do caso do Emana Pay:

- `gerar_dados.py` concentra todos os parâmetros da simulação (tamanho da base, taxas de conversão, distribuição geográfica); trocar o domínio de negócio é uma questão de ajustar essas constantes.
- `book_metricas.yml` é a única fonte de verdade das métricas; adicionar um indicador novo não exige alterar código de front-end.
- `tiers.py` isola a lógica de segmentação por maturidade; os limites de cada tier e o conteúdo dos playbooks estão em um dicionário Python simples de editar.
- `agente_ia.py` separa claramente o contrato de entrada e saída do agente do restante do sistema, o que facilita trocar o provedor de IA sem tocar no resto do código.

## Roadmap

- [ ] Autenticação e controle de acesso por perfil de usuário.
- [ ] Persistência da fila de aprovação e do log de auditoria do agente em banco, hoje em memória.
- [ ] Cascata de filtro de cidade dependente da UF selecionada.
- [ ] Testes automatizados de front-end integrados ao pipeline de CI.

## Contribuindo

Contribuições são bem-vindas. Para propor uma mudança:

1. Abra uma issue descrevendo o problema ou a melhoria antes de começar a codificar.
2. Crie um branch a partir de `main`.
3. Rode `python src/verificar.py` antes de abrir o pull request.
4. Descreva no pull request o que mudou e por quê.
