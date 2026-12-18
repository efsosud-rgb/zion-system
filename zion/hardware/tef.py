"""TEF (Transferência Eletrônica de Fundos) do Zion System.

Provedores:
- ``MockTEF``: simulação local — aprova sempre (valor > 0), gera NSU fictício.
  É o provedor usado em demonstração e quando o modo é 'manual': nesse caso
  o operador cobra na maquininha fora do sistema e apenas registra o
  pagamento — o MockTEF representa esse registro, não uma transação real.
- ``CliSiTefTEF`` / ``PayGoTEF``: stubs. Exigem o software do fornecedor
  instalado e licenciado; levantam ``NotImplementedError`` até a integração
  ser feita (ver docstrings com os passos).

Nenhum provedor aqui movimenta dinheiro de verdade sem o software do
fornecedor instalado e configurado.
"""

import random
import time


class TEFProvider:
    """Interface (ABC informal) de um provedor TEF."""

    def pay(self, amount: float, method: str) -> dict:
        """Processa um pagamento.

        Retorna dict com: ``approved`` (bool), ``auth_code`` (str),
        ``message`` (str) e ``nsu`` (str).
        """
        raise NotImplementedError


def _nsu_ficticio():
    """Gera um NSU fictício de 6 dígitos (demonstração)."""
    return f"{random.randint(0, 999999):06d}"


class MockTEF(TEFProvider):
    """TEF simulado (demonstração / modo manual).

    Aprova sempre que o valor for maior que zero. Não fala com nenhuma
    maquininha nem com nenhuma adquirente: serve para demonstração, testes
    e para o modo 'manual', em que o operador cobra na maquininha fora do
    sistema e só registra o pagamento aqui.
    """

    def pay(self, amount: float, method: str) -> dict:
        try:
            valor = float(amount)
        except (TypeError, ValueError):
            return {
                "approved": False,
                "auth_code": "",
                "message": "Valor inválido para o pagamento.",
                "nsu": "",
            }
        if valor <= 0:
            return {
                "approved": False,
                "auth_code": "",
                "message": "Valor deve ser maior que zero.",
                "nsu": "",
            }
        nsu = _nsu_ficticio()
        return {
            "approved": True,
            "auth_code": nsu,
            "message": f"Pagamento de R$ {valor:.2f} aprovado (demonstração).",
            "nsu": nsu,
        }


class CliSiTefTEF(TEFProvider):
    """TEF via Software Express CliSiTef (stub — ainda não integrado).

    Passos de integração (para o desenvolvedor responsável):
    1. Instalar o CliSiTef do fornecedor (Software Express) no PDV e obter
       o código da loja/empresa e a chave de acesso.
    2. Instalar a biblioteca cliente (DLL ``CliSiTef32I.dll`` / ``libclisitef.so``
       ou o wrapper Python correspondente) e carregá-la com ``ctypes``.
    3. Implementar ``pay()`` chamando a sequência do CliSiTef: iniciar a
       função (``IniciaFuncaoSiTefInterativo``), enviar o valor e o método
       (débito/crédito), aguardar a resposta do pinpad e coletar NSU e
       código de autorização.
    4. Tratar cancelamento pelo operador e timeout, e registrar o comprovante.

    Até lá, ``pay()`` levanta ``NotImplementedError`` — o app NÃO deve
    fingir que aprovou um pagamento real neste provedor.
    """

    def pay(self, amount: float, method: str) -> dict:
        raise NotImplementedError(
            "CliSiTef ainda não integrado: exige o software CliSiTef "
            "(Software Express) instalado e licenciado no PDV. "
            "Veja o docstring de CliSiTefTEF para os passos de integração."
        )


class PayGoTEF(TEFProvider):
    """TEF via PayGo (stub — ainda não integrado).

    Passos de integração (para o desenvolvedor responsável):
    1. Instalar o PayGo do fornecedor no PDV e obter as credenciais da loja.
    2. Instalar a biblioteca cliente/SDK do PayGo e carregá-la (``ctypes`` ou
       o wrapper Python oficial, se disponível).
    3. Implementar ``pay()`` chamando a API de venda do PayGo com valor e
       método (débito/crédito), aguardar a resposta do pinpad e coletar NSU
       e código de autorização.
    4. Tratar cancelamento pelo operador e timeout, e registrar o comprovante.

    Até lá, ``pay()`` levanta ``NotImplementedError`` — o app NÃO deve
    fingir que aprovou um pagamento real neste provedor.
    """

    def pay(self, amount: float, method: str) -> dict:
        raise NotImplementedError(
            "PayGo ainda não integrado: exige o software PayGo instalado e "
            "licenciado no PDV. Veja o docstring de PayGoTEF para os passos "
            "de integração."
        )


def get_tef_provider(settings) -> TEFProvider:
    """Cria o provedor TEF conforme as configurações.

    ``settings['tef']['provider']``: 'mock' -> MockTEF; 'manual' -> MockTEF
    (o chamador trata como cobrança manual na maquininha — ver docstring de
    MockTEF); 'clisitef' -> CliSiTefTEF; 'paygo' -> PayGoTEF.
    Qualquer outro valor cai em MockTEF.
    """
    cfg = (settings or {}).get("tef", {}) or {}
    provedor = str(cfg.get("provider", "mock")).lower()
    if provedor == "clisitef":
        return CliSiTefTEF()
    if provedor == "paygo":
        return PayGoTEF()
    # 'mock' e 'manual' (e qualquer valor desconhecido): simulação local.
    return MockTEF()
