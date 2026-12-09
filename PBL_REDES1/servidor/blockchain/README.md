# Fase 3 — camada blockchain (Besu)

Esta pasta contém o contrato Solidity do crédito VaiJunto e os scripts Python de integração. O contrato mantém o saldo, o escrow das reservas, a liberação/devolução do pagamento e a reputação. Os JSONs existentes continuam guardando dados operacionais da aplicação; não são a fonte de verdade financeira.

## Parâmetros acordados
- 3 nós Hyperledger Besu (BA, MG e SP), com uma rede privada QBFT.
- Cada passageiro recebe **2.000 VJ uma única vez** ao cadastrar a conta on-chain.
- A reserva coloca o valor em garantia (escrow); a conclusão paga o motorista; o cancelamento devolve o crédito.
- Avaliações e ocorrências são registradas no livro-razão.

## Importante sobre os três validadores
QBFT continua sendo um protocolo de prova de autoridade com votação entre validadores. Com três validadores, a rede serve para o cenário acadêmico sem requisito de tolerância bizantina, mas **não oferece tolerância a falhas bizantinas**. Se mais de um validador ficar indisponível, a produção de blocos pode parar. Não use esta configuração em produção.

## Endereços e chaves
Nunca publique chaves privadas. As carteiras dos usuários devem ficar em arquivos locais ignorados pelo Git. As chaves dos validadores também devem permanecer apenas nos volumes Docker locais.

## Integração
A aplicação Python usa Web3.py para assinar transações e consultar o contrato. Configure:
- `BESU_RPC_URL`: endpoint JSON-RPC do nó local (ex.: `http://besu-ba:8545`).
- `BESU_CHAIN_ID`: chain ID da rede.
- `BESU_CONTRACT_ADDRESS`: endereço do contrato implantado.
- `BESU_ADMIN_PRIVATE_KEY`: chave administrativa usada somente para implantação/configuração.

Compile e implante o contrato com o script de implantação da pasta `scripts`; depois configure o endereço e ABI gerados para a aplicação.

## Estados financeiros
`EmGarantia -> Pago` ocorre na conclusão da viagem; `EmGarantia -> Devolvido` ocorre no cancelamento permitido. Uma reserva não pode ser paga e devolvida duas vezes. A reputação só aceita avaliação após pagamento e uma avaliação por reserva.

## Limites do protótipo
- O contrato não decide se uma viagem realmente ocorreu: a aplicação registra a ação de conclusão.
- A confirmação de pagamento depende de transação incluída e confirmada na blockchain.
- Os arquivos JSON de perfis ainda contêm credenciais da aplicação legada; não os exponha nem os publique.
- Este protótipo é acadêmico, não auditado e não adequado a créditos com valor monetário real.
