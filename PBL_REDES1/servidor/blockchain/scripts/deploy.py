"""Compila CreditosCarona.sol e implanta no Besu. Requer BESU_ADMIN_PRIVATE_KEY."""
import json, os
from pathlib import Path
from web3 import Web3
from eth_account import Account
from solcx import compile_standard, install_solc

BASE = Path(__file__).resolve().parents[1]
SOL = BASE / "contratos" / "CreditosCarona.sol"
OUT = BASE / "artifacts"
OUT.mkdir(exist_ok=True)
install_solc("0.8.24")
source = SOL.read_text(encoding="utf-8")
compiled = compile_standard({
 "language":"Solidity","sources":{"CreditosCarona.sol":{"content":source}},
 "settings":{"optimizer":{"enabled":True,"runs":200},"outputSelection":{"*":{"*":["abi","evm.bytecode.object"]}}}
}, solc_version="0.8.24")
artifact = compiled["contracts"]["CreditosCarona.sol"]["CreditosCarona"]
(OUT/"CreditosCarona.abi.json").write_text(json.dumps(artifact["abi"],indent=2),encoding="utf-8")
w3=Web3(Web3.HTTPProvider(os.getenv("BESU_RPC_URL","http://127.0.0.1:8545")))
if not w3.is_connected(): raise SystemExit("Besu indisponivel")
key=os.getenv("BESU_ADMIN_PRIVATE_KEY")
if not key: raise SystemExit("Defina BESU_ADMIN_PRIVATE_KEY")
acct=Account.from_key(key)
factory=w3.eth.contract(abi=artifact["abi"],bytecode=artifact["evm"]["bytecode"]["object"])
tx=factory.constructor().build_transaction({"from":acct.address,"nonce":w3.eth.get_transaction_count(acct.address),"chainId":w3.eth.chain_id,"gas":5000000,"gasPrice":w3.eth.gas_price})
signed=acct.sign_transaction(tx); txh=w3.eth.send_raw_transaction(signed.raw_transaction)
receipt=w3.eth.wait_for_transaction_receipt(txh,timeout=120)
if receipt.status != 1: raise SystemExit("Deploy revertido")
(OUT/"address.json").write_text(json.dumps({"address":receipt.contractAddress,"tx":txh.hex()},indent=2),encoding="utf-8")
print("Contrato:",receipt.contractAddress)
