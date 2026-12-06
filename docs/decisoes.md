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
- `ChargeItem`: os lançamentos de conta não habilitam perguntas novas para o
  assistente (seriam úteis para detectar perda de faturamento).
- Regras de repasse que variam por convênio.