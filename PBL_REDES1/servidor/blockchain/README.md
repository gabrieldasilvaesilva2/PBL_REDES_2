# Fase 3 — blockchain Besu integrada ao PBL_REDES1

## O que foi adicionado
- Contrato `CreditosCarona.sol`: emissão de 2.000 VJ para passageiro uma única vez, registro de carteira de motorista sem emissão, saldo, escrow, pagamento, devolução, avaliação e ocorrência.
- Serviço Python Web3.py para carteiras locais e transações.
- Script de compilação/implantação.
- Compose inicial com três nós Besu (BA/MG/SP).

## Atenção: configuração da rede
O compose é o esqueleto dos três nós. Antes de iniciar, gere as chaves dos validadores e o genesis QBFT correspondente e preencha os arquivos de configuração indicados. O compose não deve ser considerado pronto para produção. O projeto não implementa tolerância bizantina: três validadores atendem o cenário de laboratório solicitado, mas não toleram falhas bizantinas.

## Requisitos
Python 3.11+ e Docker Desktop. Instale dependências:
```bash
pip install -r blockchain/requirements.txt
```

## Carteiras e segurança
A integração cria carteiras custodiais em `blockchain/carteiras/<hash>.json`. Elas são segredos locais e estão no `.gitignore`. Não versionar chaves privadas. Configure `BESU_ADMIN_PRIVATE_KEY` e `BESU_RPC_URL` no ambiente local. O administrador registra os endereços e decide se a conta é passageiro (recebe 2.000 VJ) ou motorista (saldo inicial zero).

## Implantação do contrato
Com um Besu QBFT ativo e uma conta administrativa financiada:
```bash
python blockchain/scripts/deploy.py
```
O script cria `blockchain/artifacts/CreditosCarona.abi.json` e `address.json`. Configure o endereço RPC no processo do servidor.

## Integração no fluxo da aplicação
O módulo `blockchain/servico.py` expõe:
- `registrar_usuario(hash_email, email, tipo)`
- `reservar(id_reserva, hash_motorista, hash_passageiro, valor_creditos)`
- `finalizar(id_reserva, hash_usuario)`
- `cancelar(id_reserva, hash_usuario)`
- `saldo(hash_email)`
- `avaliar(id_reserva, hash_email, nota)`

A camada TCP existente continua responsável pelo cadastro, busca e exibição de caronas. O chamador deve executar a transação financeira e só confirmar a operação local após confirmação on-chain. A reconciliação entre JSON e blockchain deve ser tratada em caso de timeout: uma transação enviada pode ter sido minerada mesmo se o cliente não recebeu a resposta.

## Regras financeiras
- Reserva: crédito sai do passageiro e fica em escrow.
- Conclusão: passageiro ou motorista chama `finalizar`; valor vai ao motorista.
- Cancelamento: passageiro ou motorista chama `cancelar`; valor retorna ao passageiro.
- Avaliação: passageiro avalia de 1 a 5 após pagamento; uma avaliação por reserva.
- Valores em VJ usam 18 casas decimais no contrato; o serviço converte créditos inteiros/decimais.

## Limitações acadêmicas
O contrato não prova que a viagem aconteceu. A conclusão é uma declaração de uma das partes autorizadas. O cadastro on-chain depende da chave administrativa. Esta versão é uma base de integração educacional, não foi auditada e não deve receber dinheiro real.
