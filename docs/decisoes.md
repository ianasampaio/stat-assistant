# Decisões de projeto

Registro curto das principais escolhas do projeto e dos motivos de cada uma.

## Dados sintéticos gerados pelo Synthea
O projeto lida com dados de saúde, então dados reais estão fora de questão.
O Synthea gera pacientes, atendimentos e cobranças em FHIR, com seed fixa
(`-s 42`) para que os dados sejam reproduzíveis. Só o comando é versionado;
os dados gerados ficam fora do Git. Dados reais anonimizados foram descartados
pelo risco de LGPD e pela dificuldade de acesso. Os nomes do Synthea são
americanos e vêm com números (`Maryetta775 Rowe323`); os médicos recebem nomes
brasileiros e CRM fictícios gerados pela Faker (`pt_BR`), com a mesma seed.

## Glosas e recursos gerados pelo script de adaptação
O Synthea segue o modelo americano: a diferença entre cobrado e pago é
coparticipação do paciente, não recusa do convênio, e por isso não é usada
como glosa. O script gera as glosas item a item, com motivos da tabela TISS e
um perfil por convênio (frequência e motivos diferentes), para que existam
padrões a serem encontrados. Os padrões são fictícios, não estatísticas reais.

## Hospitais e vínculos fictícios, gerados pelo script
As organizações do Synthea não são usadas: cada uma tem um único médico, o que
deixaria cada médico preso a um só hospital. O script cria hospitais fictícios
e sorteia, com seed, um ou dois hospitais para cada médico e, para cada
atendimento, um dos hospitais do médico que o realizou. Assim, um mesmo médico
recebe por regras de repasse diferentes, o que permite perguntas como "em qual
hospital eu ganho mais pelo mesmo procedimento?".

## Convênios fictícios mapeados a partir dos planos do Synthea
Os 9 planos americanos com cobertura viram 5 convênios fictícios por um
mapeamento fixo no `config.py`, sem sorteio; os planos públicos (Medicaid,
Medicare) não viram SUS, que não segue a glosa TISS da mesma forma. Guias sem
plano (`NO_INSURANCE`) viram "Particular", sem glosa. O perfil de glosa de cada
convênio (taxa e motivos preferidos) fica só no `config.py` e nunca vai para o
banco, para que o assistente encontre os padrões nos dados em vez de lê-los
numa tabela. Os 15 motivos de glosa são códigos ativos da tabela TISS 38,
conferidos na API da ANS.

## Guias só com honorários médicos
A guia leva apenas o que gera honorário para o médico do atendimento: a
consulta e os procedimentos que ele mesmo realiza. A consulta vem da linha do
atendimento, que no Synthea não tem valor, e o código TUSS depende do local
(`Encounter.class`): consultório (10101012), pronto-socorro (10101039), visita
hospitalar (10102019) ou domicílio (10101020). Telemedicina usa o código de
consultório, que é como a teleconsulta é cobrada. Atendimentos do tipo
"Outpatient procedure" não geram consulta, porque o honorário vem do
procedimento e cobrar os dois costuma ser glosado.

Dos 306 códigos SNOMED com valor, 57 são procedimentos médicos. Ficam fora da
guia os exames de laboratório, enfermagem, terapias de outros profissionais,
insumos, questionários, componentes da consulta ou da cirurgia (já cobertos
pelo código principal; seriam cobrança dupla) e os exames laudados por outro
especialista, como imagem, ECG, ecocardiograma e espirometria, porque o médico
da guia não é quem os realiza. LOINC (exames e questionários) e CVX (vacinas)
também ficam fora. A classificação está em
`data_generator/etl/data/snomed_procedure_classification.csv` e o mapeamento
das consultas, no `config.py`.

Cada procedimento médico recebe um código TUSS (tabela 22, vigente na API da
ANS), gravado no mesmo CSV. Nove códigos ficam sem TUSS e não entram na guia
(32 itens, 1,6%): anestesia e intubação, cobradas pelo anestesista; episiotomia,
condução do trabalho de parto e cateter arterial, já incluídos no procedimento
principal; e três procedimentos sem equivalente na tabela.

## Preços fictícios por código TUSS, com fator por convênio
Não existe tabela pública de honorários: a CBHPM é paga e cada convênio negocia
a sua. Cada código TUSS recebe um preço base fictício, em ordem de grandeza
plausível, em `data_generator/etl/data/tuss_prices.csv`. Cada convênio paga o
preço base vezes um fator (de 0,85 a 1,50 no Particular). O fator fica só no
`config.py`, como o perfil de glosa, para que a diferença entre convênios seja
encontrada nos dados. Os preços não mudam ao longo do tempo.

## Faturamento a partir de 2021
O Synthea gera o histórico de vida inteira dos pacientes, com atendimentos desde
1925. Só os atendimentos de 2021 em diante viram guias (2.797), para não aplicar
uma única tabela de preços a décadas de história. A data de referência é a mesma
data final do Synthea (28/11/2026): eventos sorteados depois dela ainda não
aconteceram, por isso há guias sem resposta, recursos pendentes e o mês corrente
em aberto.

## Glosas coerentes com o item
O motivo é sorteado só entre os que fazem sentido para o item: permanência
hospitalar (1903) só em internação, prazo de retorno (1823) só em consulta,
ausência de laudo (1822) só em procedimento e sexo incompatível (1802) só em
procedimento obstétrico ou contraceptivo. O valor a maior (1705) glosa só parte
do item; os outros motivos glosam o item inteiro. Cada guia tem no máximo um
recurso, só com os itens contestados, e o convênio aceita ou nega cada item por
inteiro.

## Sorteios independentes por guia
Os sorteios de cada guia (hospital, glosa, datas e recurso) usam um gerador
próprio, com a seed e o id da guia no Synthea. Assim, incluir ou retirar uma
guia não muda o resultado das outras, e a ordem de leitura dos arquivos não
importa.

## Ids UUID derivados da chave natural
Todas as tabelas usam `uuid` como chave. O id não é sorteado: é um `uuid5` da
chave natural da linha (NPI do médico, CNPJ do hospital, id do Claim no
Synthea), então a mesma linha tem o mesmo id em toda carga. Isso mantém a carga
idempotente e faz o `id` do médico que vai no token continuar válido depois de
recarregar o banco. Ids gerados ao acaso mudariam a cada carga. O id não é
segredo: quem tem o código e a chave natural consegue recalculá-lo, o que é
aceitável com dados sintéticos.

## Claim e ClaimResponse como fonte da verdade da cobrança
O projeto tem a perspectiva do prestador. Na troca entre hospital e convênio,
a cobrança é o `Claim` e a resposta (análise e glosa) é o `ClaimResponse`,
equivalente ao demonstrativo de análise de conta do TISS. O EOB gerado pelo
Synthea é convertido em `ClaimResponse`. Esses registros nunca são alterados.

## Recurso de glosa como novo Claim ligado ao original
O recurso é um novo `Claim` que contém só os itens contestados e aponta para o
original pelo campo `related`. A resposta do convênio é o `ClaimResponse`
desse novo `Claim`. O histórico completo fica preservado, seguindo o padrão FHIR.

## EOB como fechamento por guia, sempre gerado e nunca editado
O EOB consolida, para cada guia, o resultado final: valor cobrado, glosado,
recuperado em recurso e pago. Ele é sempre gerado a partir dos `Claim` e
`ClaimResponse` (vale a resposta mais recente de cada item) e tem status
parcial, enquanto há recurso pendente, ou final. Isso simplifica as consultas
do assistente, que não precisa reconstruir o histórico a cada pergunta.

## Repasse modelado em tabelas próprias, fora do FHIR
O FHIR é um padrão de interoperabilidade; o repasse é uma regra interna entre
hospital e médico, diferente em cada hospital. O `PaymentReconciliation` foi
considerado, mas representa o pagamento do convênio ao prestador, e encaixar
nele as regras de cada hospital é difícil de manter. O repasse usa tabelas
próprias: regras, fechamento mensal e itens de repasse com memória de cálculo,
para que o assistente explique cada valor sem recalcular nada. Um fechamento
mensal fechado não é mais alterado.

## Regras de repasse por hospital, com exceção por médico e vigência
Cada hospital tem uma regra geral, e um médico pode ter uma exceção
negociada; a regra mais específica vence. Regras não são editadas: uma nova
encerra a anterior, para que repasses antigos continuem explicáveis. As
vigências de um mesmo nível não podem se sobrepor nem deixar buracos.
As regras gerais são fixas no `config.py`, cada hospital com uma mudança no
período; as exceções são sorteadas para cerca de 15% dos vínculos, com alguns
pontos a mais de repasse e duração de 6 a 24 meses ou sem fim.

## Tipo de glosa definido pelo motivo TISS
Ser administrativa (falha do hospital) ou técnica (questionamento clínico) é
uma característica do motivo, guardada uma única vez na tabela de motivos.
A regra de repasse define quanto o médico recebe sobre cada tipo de glosa,
de 0% (absorve a glosa) a 100% (recebe integral).

## Ajustes de repasse por recálculo
Ajuste = repasse recalculado com os valores atuais do item − total já
repassado, usando a regra vigente na data do atendimento. Somar o valor
recuperado diretamente gera pagamento em duplicidade quando a glosa era
administrativa, porque o hospital já tinha pago o médico. Assim, a soma dos
repasses de um item sempre bate com o repasse recalculado.

## Fora do escopo
- Claims de farmácia: são medicamentos, não honorários médicos.
- Odontologia: os itens com códigos CDT (126 códigos, 5% dos itens) e a extração
  de dente siso. O repasse odontológico segue regras próprias e não é o foco do
  assistente.
- `ChargeItem`: os lançamentos de conta não habilitam perguntas novas para o
  assistente (seriam úteis para detectar perda de faturamento).
- Regras de repasse que variam por convênio.