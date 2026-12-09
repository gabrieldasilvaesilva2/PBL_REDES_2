"""Integração custodial com o contrato CreditosCarona. Apenas para ambiente acadêmico local."""
import json, os, hashlib
from pathlib import Path
from web3 import Web3
from eth_account import Account

BASE = Path(__file__).resolve().parent
WALLETS = BASE / "carteiras"
ABI_PATH = BASE / "artifacts" / "CreditosCarona.abi.json"
ADDRESS_PATH = BASE / "artifacts" / "address.json"

def _config():
    rpc = os.getenv("BESU_RPC_URL", "http://127.0.0.1:8545")
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 10}))
    if not w3.is_connected(): raise RuntimeError(f"Besu indisponivel em {rpc}")
    if not ABI_PATH.exists() or not ADDRESS_PATH.exists():
        raise RuntimeError("Contrato nao implantado. Execute blockchain/scripts/deploy.py.")
    abi = json.loads(ABI_PATH.read_text(encoding="utf-8"))
    address = json.loads(ADDRESS_PATH.read_text(encoding="utf-8"))["address"]
    return w3, w3.eth.contract(address=Web3.to_checksum_address(address), abi=abi)

def _hash_usuario(email):
    return Web3.keccak(text=email.strip().lower())

def _wallet_path(email_hash):
    WALLETS.mkdir(parents=True, exist_ok=True)
    return WALLETS / f"{email_hash}.json"

def obter_ou_criar_carteira(email_hash):
    path = _wallet_path(email_hash)
    if path.exists(): return json.loads(path.read_text(encoding="utf-8"))
    acct = Account.create()
    dados = {"address": acct.address, "private_key": acct.key.hex()}
    path.write_text(json.dumps(dados, indent=2), encoding="utf-8")
    try: os.chmod(path, 0o600)
    except OSError: pass
    return dados

def _assinar_enviar(w3, contrato, conta, func):
    tx = func.build_transaction({
        "from": conta.address, "nonce": w3.eth.get_transaction_count(conta.address),
        "chainId": w3.eth.chain_id, "gas": 700000,
        "gasPrice": w3.eth.gas_price
    })
    assinado = conta.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(assinado.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    if receipt.status != 1: raise RuntimeError("Transacao blockchain revertida")
    return tx_hash.hex()

def registrar_usuario(email_hash, email, tipo):
    w3, contrato = _config()
    carteira = obter_ou_criar_carteira(email_hash)
    existente = contrato.functions.carteiraPorUsuario(_hash_usuario(email)).call()
    if existente != "0x0000000000000000000000000000000000000000":
        return carteira["address"]
    chave = os.getenv("BESU_ADMIN_PRIVATE_KEY")
    if not chave: raise RuntimeError("BESU_ADMIN_PRIVATE_KEY nao configurada")
    admin = Account.from_key(chave)
    _assinar_enviar(w3, contrato, admin, contrato.functions.registrarConta(
        Web3.to_checksum_address(carteira["address"]), _hash_usuario(email), tipo == "passageiro"))
    return carteira["address"]

def _conta_usuario(email_hash):
    dados = json.loads(_wallet_path(email_hash).read_text(encoding="utf-8"))
    return Account.from_key(dados["private_key"])

def reservar(id_reserva, hash_motorista, email_passageiro_hash, valor_creditos):
    w3, contrato = _config()
    conta = _conta_usuario(email_passageiro_hash)
    return _assinar_enviar(w3, contrato, conta, contrato.functions.reservar(
        Web3.keccak(text=id_reserva), bytes.fromhex(hash_motorista), int(round(float(valor_creditos) * 10**18))))

def finalizar(id_reserva, email_hash):
    w3, contrato = _config()
    conta = _conta_usuario(email_hash)
    return _assinar_enviar(w3, contrato, conta, contrato.functions.concluir(Web3.keccak(text=id_reserva)))

def cancelar(id_reserva, email_hash):
    w3, contrato = _config()
    conta = _conta_usuario(email_hash)
    return _assinar_enviar(w3, contrato, conta, contrato.functions.cancelar(Web3.keccak(text=id_reserva)))

def saldo(email_hash):
    w3, contrato = _config()
    dados = json.loads(_wallet_path(email_hash).read_text(encoding="utf-8"))
    return contrato.functions.saldo(Web3.to_checksum_address(dados["address"])).call() / 10**18

def avaliar(id_reserva, email_hash, nota):
    w3, contrato = _config()
    conta = _conta_usuario(email_hash)
    return _assinar_enviar(w3, contrato, conta, contrato.functions.avaliar(Web3.keccak(text=id_reserva), int(nota)))
