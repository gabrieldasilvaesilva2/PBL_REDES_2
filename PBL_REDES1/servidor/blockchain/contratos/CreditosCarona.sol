// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/**
 * Livro financeiro da rede de caronas.
 * Token fungível simples, escrow por reserva e reputação on-chain.
 * Contrato didático: não substitui auditoria de segurança.
 */
contract CreditosCarona {
    string public constant name = "Credito VaiJunto";
    string public constant symbol = "VJ";
    uint8 public constant decimals = 18;
    uint256 public constant CREDITO_INICIAL = 2_000 * 10 ** 18;

    address public immutable administrador;
    uint256 public totalSupply;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    mapping(bytes32 => address) public carteiraPorUsuario;
    mapping(address => bytes32) public usuarioPorCarteira;
    mapping(bytes32 => bool) public cadastroRealizado;

    enum Estado { Inexistente, EmGarantia, Pago, Devolvido }
    struct Reserva {
        address passageiro;
        address motorista;
        uint256 valor;
        Estado estado;
    }
    mapping(bytes32 => Reserva) public reservas;

    mapping(address => uint256) public somaAvaliacoes;
    mapping(address => uint256) public quantidadeAvaliacoes;
    mapping(bytes32 => bool) public avaliacaoRealizada;

    event ContaRegistrada(bytes32 indexed usuarioHash, address indexed carteira, uint256 creditos);
    event Transfer(address indexed from, address indexed to, uint256 value);
    event ReservaGarantida(bytes32 indexed reservaId, address indexed passageiro, address indexed motorista, uint256 valor);
    event PagamentoLiberado(bytes32 indexed reservaId, address indexed motorista, uint256 valor);
    event ReservaDevolvida(bytes32 indexed reservaId, address indexed passageiro, uint256 valor);
    event AvaliacaoRegistrada(bytes32 indexed reservaId, address indexed motorista, uint8 nota);
    event OcorrenciaRegistrada(bytes32 indexed reservaId, bytes32 indexed autorHash, bytes32 ocorrenciaHash);

    modifier somenteAdministrador() {
        require(msg.sender == administrador, "Somente administrador");
        _;
    }

    constructor() { administrador = msg.sender; }

    function registrarConta(bytes32 usuarioHash) external {
        require(usuarioHash != bytes32(0), "Hash invalido");
        require(!cadastroRealizado[usuarioHash], "Credito inicial ja emitido");
        require(usuarioPorCarteira[msg.sender] == bytes32(0), "Carteira ja vinculada");
        cadastroRealizado[usuarioHash] = true;
        carteiraPorUsuario[usuarioHash] = msg.sender;
        usuarioPorCarteira[msg.sender] = usuarioHash;
        balanceOf[msg.sender] += CREDITO_INICIAL;
        totalSupply += CREDITO_INICIAL;
        emit Transfer(address(0), msg.sender, CREDITO_INICIAL);
        emit ContaRegistrada(usuarioHash, msg.sender, CREDITO_INICIAL);
    }

    function transfer(address destino, uint256 valor) external returns (bool) {
        require(destino != address(0) && balanceOf[msg.sender] >= valor, "Transferencia invalida");
        balanceOf[msg.sender] -= valor;
        balanceOf[destino] += valor;
        emit Transfer(msg.sender, destino, valor);
        return true;
    }

    function reservar(bytes32 reservaId, bytes32 motoristaHash, uint256 valor) external {
        require(reservaId != bytes32(0) && reservas[reservaId].estado == Estado.Inexistente, "Reserva existente");
        address motorista = carteiraPorUsuario[motoristaHash];
        require(motorista != address(0) && motorista != msg.sender, "Motorista invalido");
        require(valor > 0 && balanceOf[msg.sender] >= valor, "Saldo insuficiente");
        balanceOf[msg.sender] -= valor;
        balanceOf[address(this)] += valor;
        reservas[reservaId] = Reserva(msg.sender, motorista, valor, Estado.EmGarantia);
        emit Transfer(msg.sender, address(this), valor);
        emit ReservaGarantida(reservaId, msg.sender, motorista, valor);
    }

    function concluir(bytes32 reservaId) external {
        Reserva storage r = reservas[reservaId];
        require(r.estado == Estado.EmGarantia, "Reserva nao esta em garantia");
        require(msg.sender == r.passageiro || msg.sender == r.motorista, "Sem permissao");
        r.estado = Estado.Pago;
        balanceOf[address(this)] -= r.valor;
        balanceOf[r.motorista] += r.valor;
        emit Transfer(address(this), r.motorista, r.valor);
        emit PagamentoLiberado(reservaId, r.motorista, r.valor);
    }

    function cancelar(bytes32 reservaId) external {
        Reserva storage r = reservas[reservaId];
        require(r.estado == Estado.EmGarantia, "Reserva nao esta em garantia");
        require(msg.sender == r.passageiro || msg.sender == r.motorista, "Sem permissao");
        r.estado = Estado.Devolvido;
        balanceOf[address(this)] -= r.valor;
        balanceOf[r.passageiro] += r.valor;
        emit Transfer(address(this), r.passageiro, r.valor);
        emit ReservaDevolvida(reservaId, r.passageiro, r.valor);
    }

    function avaliar(bytes32 reservaId, uint8 nota) external {
        Reserva storage r = reservas[reservaId];
        require(r.estado == Estado.Pago, "Viagem ainda nao concluida");
        require(msg.sender == r.passageiro, "Somente passageiro avalia");
        require(nota >= 1 && nota <= 5, "Nota deve ser de 1 a 5");
        require(!avaliacaoRealizada[reservaId], "Reserva ja avaliada");
        avaliacaoRealizada[reservaId] = true;
        somaAvaliacoes[r.motorista] += nota;
        quantidadeAvaliacoes[r.motorista] += 1;
        emit AvaliacaoRegistrada(reservaId, r.motorista, nota);
    }

    function registrarOcorrencia(bytes32 reservaId, bytes32 autorHash, bytes32 ocorrenciaHash) external {
        Reserva storage r = reservas[reservaId];
        require(r.estado != Estado.Inexistente, "Reserva inexistente");
        require(msg.sender == r.passageiro || msg.sender == r.motorista, "Sem permissao");
        require(ocorrenciaHash != bytes32(0), "Ocorrencia vazia");
        emit OcorrenciaRegistrada(reservaId, autorHash, ocorrenciaHash);
    }

    function saldo(address conta) external view returns (uint256) { return balanceOf[conta]; }

    function reputacao(address motorista) external view returns (uint256 media, uint256 total) {
        total = quantidadeAvaliacoes[motorista];
        media = total == 0 ? 0 : somaAvaliacoes[motorista] / total;
    }
}
