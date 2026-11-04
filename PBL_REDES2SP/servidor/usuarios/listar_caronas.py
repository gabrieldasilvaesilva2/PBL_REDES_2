from datetime import datetime

import networkx as nx

from p2p.cliente_p2p import carona_existe
from p2p.config_rede import SERVIDOR_ID
from .cancelar_viagem import cancelar_reserva_passageiro, curar_registro_motorista, servidor_da_carona
from .gerenciador_de_usuario import ler_usuario
from .gerenciador_de_viagens import ler_carona, listar_caronas_ativas, resumo_passageiros, resumo_perna


# ----------------------------------------------------------------- busca
def buscar_carona(procurar_carona, grafo, caronas_remotas=None):
    """caronas_remotas = caronas dos OUTROS servidores (vindas pela API P2P), somadas às deste."""
    try:
        saida = procurar_carona.get("cidade_saida")
        chegada = procurar_carona.get("cidade_chegada")

        # Lê a pasta de caronas (um arquivo por carona, gravação atômica)
        caronas_ativas = listar_caronas_ativas()
        caronas_ativas.update(caronas_remotas or {})
        if not caronas_ativas:
            return True, []

        caronas_diretas = []
        caronas_conexao = []

        # 1. Busca por Caronas DIRETAS
        for id_carona, dados in caronas_ativas.items():
            perna, erro = resumo_perna(dados, saida, chegada)
            if erro or perna["vagas_disponiveis"] <= 0:
                continue
            caronas_diretas.append({
                "tipo": "DIRETA",
                "id_carona": id_carona,
                "servidor": perna["servidor"],
                "motorista": perna["motorista"],
                "carro": perna["carro"],
                "cor_carro": perna["cor_carro"],
                "data": perna["data"],
                "trecho_solicitado": perna["trecho"],
                "horarios": perna["horarios"],
                "pontos_parada": perna["pontos_parada"],
                "preco_total": perna["preco"],
                "vagas_disponiveis": perna["vagas_disponiveis"],
                "trechos_viagem": [{k: perna[k] for k in (
                    "id_carona", "servidor", "motorista", "carro", "cor_carro", "trecho",
                    "horarios", "pontos_parada", "preco")}],
            })

        if caronas_diretas:
            return True, caronas_diretas

        # 2. Auxílio do Grafo para encontrar cidades de conexão válidas fisicamente
        cidades_conexao_validas = set()
        if grafo:
            try:
                for path in nx.all_simple_paths(grafo, source=saida, target=chegada, cutoff=3):
                    for cidade in path[1:-1]:
                        cidades_conexao_validas.add(cidade)
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                pass

        # 3. Busca por CONEXÃO (data, horário e vagas por trecho)
        for id_c1, dados1 in caronas_ativas.items():
            rota1 = dados1.get("rota", [])
            if saida not in rota1:
                continue
            idx_s = rota1.index(saida)

            for i in range(idx_s + 1, len(rota1)):
                cidade_conexao = rota1[i]
                if cidades_conexao_validas and cidade_conexao not in cidades_conexao_validas:
                    continue

                perna1, erro1 = resumo_perna(dados1, saida, cidade_conexao)
                if erro1 or perna1["vagas_disponiveis"] <= 0:
                    continue

                for id_c2, dados2 in caronas_ativas.items():
                    if id_c1 == id_c2:
                        continue
                    if dados1.get("data") != dados2.get("data"):
                        continue
                    perna2, erro2 = resumo_perna(dados2, cidade_conexao, chegada)
                    if erro2 or perna2["vagas_disponiveis"] <= 0:
                        continue

                    hora_chegada_c1 = dados1.get("horarios_trechos", {}).get(cidade_conexao)
                    hora_partida_c2 = dados2.get("horarios_trechos", {}).get(cidade_conexao)
                    if not (hora_chegada_c1 and hora_partida_c2):
                        continue
                    try:
                        t_chegada = datetime.strptime(hora_chegada_c1, "%H:%M")
                        t_partida = datetime.strptime(hora_partida_c2, "%H:%M")
                    except ValueError:
                        continue
                    if t_partida <= t_chegada:
                        continue

                    legs = []
                    for p in (perna1, perna2):
                        legs.append({k: p[k] for k in (
                            "id_carona", "servidor", "motorista", "carro", "cor_carro", "trecho",
                            "horarios", "pontos_parada", "preco")})
                    caronas_conexao.append({
                        "tipo": "CONEXAO",
                        "ids_caronas": [id_c1, id_c2],
                        "trecho_1": {
                            "id_carona": id_c1,
                            "servidor": perna1["servidor"],
                            "motorista": perna1["motorista"],
                            "carro": perna1["carro"],
                            "cor_carro": perna1["cor_carro"],
                            "trecho": perna1["trecho"],
                            "chegada_conexao": hora_chegada_c1,
                            "horarios": perna1["horarios"],
                            "pontos_parada": perna1["pontos_parada"],
                        },
                        "trecho_2": {
                            "id_carona": id_c2,
                            "servidor": perna2["servidor"],
                            "motorista": perna2["motorista"],
                            "carro": perna2["carro"],
                            "cor_carro": perna2["cor_carro"],
                            "trecho": perna2["trecho"],
                            "partida_conexao": hora_partida_c2,
                            "horarios": perna2["horarios"],
                            "pontos_parada": perna2["pontos_parada"],
                        },
                        "trechos_viagem": legs,
                        "data": dados1.get("data"),
                        "preco_total": perna1["preco"] + perna2["preco"],
                        "vagas_disponiveis": min(perna1["vagas_disponiveis"], perna2["vagas_disponiveis"]),
                    })

        return True, caronas_conexao

    except Exception as e:
        return False, f"Erro interno ao buscar caronas: {str(e)}"


# ------------------------------------------- exibição: sempre da fonte atualizada
def _visao_motorista(registro, carona):
    """Viagem do motorista com os dados AO VIVO do arquivo da carona (vagas e passageiros com nome)."""
    passageiros = resumo_passageiros(carona)
    return {
        "id_carona": carona.get("id_carona"),
        "status": "ativa",
        "motorista": carona.get("motorista"),
        "carro": carona.get("carro"),
        "cor_carro": carona.get("cor_carro"),
        "rota": carona.get("rota"),
        "data": carona.get("data"),
        "horarios_trechos": carona.get("horarios_trechos", {}),
        "pontos_parada": carona.get("pontos_parada", {}),
        "precos_trechos": carona.get("precos_trechos", {}),
        "vagas_por_trecho": carona.get("vagas_por_trecho", {}),
        "vagas_iniciais": carona.get("vagas_iniciais"),
        "passageiros": [{"nome": p["nome"], "trecho": p["trecho"]} for p in passageiros],
        "total_passageiros": len(passageiros),
    }


def _carona_viva(registro, id_carona):
    """A carona ainda existe? Pergunta ao servidor dono (se não responder, assume que sim: não apaga por dúvida)."""
    servidor = servidor_da_carona(registro, id_carona)
    if servidor == SERVIDOR_ID:
        return ler_carona(id_carona) is not None
    return carona_existe(servidor, id_carona) is not False


def listar_caronas_ativas_usuario(tipo_usuario, hash_email):
    """
    Lista as caronas ATIVAS já cruzando perfil x arquivo da carona.
    Se o perfil aponta para uma carona que não existe mais (sobra de falha antiga),
    o registro é fechado na hora, em vez de continuar aparecendo na tela.
    """
    tipo_usuario = (tipo_usuario or "").lower()
    try:
        perfil = ler_usuario(tipo_usuario, hash_email)
    except ValueError:
        return False, "Erro: tipo_usuario ou hash_email inválido."
    if perfil is None:
        return False, "Erro: Arquivo do usuário não encontrado."

    lista = []
    for reg in perfil["corridas_ativas"]:
        if tipo_usuario == "motorista":
            carona = ler_carona(reg.get("id_carona"))
            if carona is None:
                curar_registro_motorista(hash_email, reg.get("id_carona"))
                continue
            lista.append(_visao_motorista(reg, carona))
        else:
            ids = reg.get("ids_caronas", [])
            if any(not _carona_viva(reg, i) for i in ids):
                cancelar_reserva_passageiro(
                    hash_email, reg.get("id_reserva"), reg.get("id_carona"),
                    status="cancelada_carona_inexistente")
                continue
            lista.append(reg)
    return True, lista


def listar_historico_usuario(tipo_usuario, hash_email):
    """Histórico completo (ativas e inativas), depois de sincronizar com as caronas existentes."""
    tipo_usuario = (tipo_usuario or "").lower()
    ok, ativas = listar_caronas_ativas_usuario(tipo_usuario, hash_email)   # também faz a autocura
    if not ok:
        return False, ativas
    perfil = ler_usuario(tipo_usuario, hash_email)
    historico = perfil["historico_corridas"]
    if tipo_usuario == "motorista":
        vivas = {v["id_carona"]: v for v in ativas}
        for reg in historico:
            if reg.get("status") == "ativa" and reg.get("id_carona") in vivas:
                reg["passageiros"] = vivas[reg["id_carona"]]["passageiros"]
    return True, historico
