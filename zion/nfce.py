"""NFC-e (demonstração) do Zion System.

ATENÇÃO: este módulo NÃO emite NFC-e real. O único provedor disponível é o
``DemoNFeProvider``: ele gera chave de acesso, XML estruturado e DANFE em
texto apenas para demonstração e testes, com a marcação clara
"Demonstração — sem valor fiscal" em todos os documentos gerados.

Para emitir NFC-e real no futuro, plugar um provedor com a biblioteca
``pynfe`` (ou equivalente) e certificado digital A1:
1. Instalar ``pynfe`` e guardar o certificado A1 (.pfx) com senha no
   cofre de credenciais — nunca no repositório.
2. Implementar uma subclasse de ``NFeProvider`` que monte o XML da NFC-e
   (modelo 65) com os dados do emitente, assine com o certificado e envie
   para a SEFAZ do estado (ambiente de homologação primeiro).
3. Trocar ``get_nfce_provider`` para devolver o provedor real quando
   ``settings['nfce']['ambiente'] == 'producao'`` e houver certificado
   configurado; manter o DemoNFeProvider como fallback de demonstração.
"""

import hashlib
from datetime import datetime

try:
    from zion.hardware.printer import format_danfe_text
except Exception:  # pragma: no cover - import direto sem pacote
    format_danfe_text = None

# Códigos IBGE das UFs (os dois primeiros dígitos da chave de acesso).
CODIGOS_UF = {
    "AC": "12", "AL": "27", "AM": "13", "AP": "16", "BA": "29", "CE": "23",
    "DF": "53", "ES": "32", "GO": "52", "MA": "21", "MG": "31", "MS": "50",
    "MT": "51", "PA": "15", "PB": "25", "PE": "26", "PI": "22", "PR": "41",
    "RJ": "33", "RN": "24", "RO": "11", "RR": "14", "RS": "43", "SC": "42",
    "SE": "28", "SP": "35", "TO": "17",
}

AVISO_DEMONSTRACAO = "DEMONSTRAÇÃO — SEM VALOR FISCAL"


def _digito_verificador_mod11(chave_43: str) -> str:
    """Dígito verificador módulo 11 da chave de acesso (43 dígitos -> 1 dígito)."""
    soma = 0
    peso = 2
    for digito in reversed(chave_43):
        soma += int(digito) * peso
        peso = peso + 1 if peso < 9 else 2
    resto = soma % 11
    dv = 11 - resto
    return "0" if dv >= 10 else str(dv)


def _so_digitos(texto) -> str:
    return "".join(ch for ch in str(texto or "") if ch.isdigit())


def gerar_chave_acesso(cnpj, serie, numero, data, cnf, modelo="65", uf="RJ") -> str:
    """Gera a chave de acesso de 44 dígitos de uma NFC-e/NF-e.

    NOTA: o contrato lista a assinatura como
    ``gerar_chave_acesso(cnpj, modelo='65', serie, numero, data, uf='RJ', cnf)``,
    mas essa ordem é inválida em Python (parâmetro sem padrão depois de
    parâmetro com padrão). A ordem foi ajustada para
    ``(cnpj, serie, numero, data, cnf, modelo='65', uf='RJ')``, mantendo
    todos os nomes — chamadas com argumentos nomeados continuam iguais.

    Layout: cUF(2) + AAMM(4) + CNPJ(14) + modelo(2) + série(3) + número(9)
    + tpEmis(1) + cNF(8) + cDV(1, módulo 11).
    ``data`` pode ser str "YYYY-MM-DD" (ou "YYYY-MM-DD HH:MM:SS") ou datetime.
    ``cnf`` é o código numérico de 8 dígitos (será completado com zeros).
    """
    if isinstance(data, datetime):
        aamm = data.strftime("%y%m")
    else:
        digitos_data = _so_digitos(str(data))[:6]
        if len(digitos_data) < 4:
            raise ValueError("Data inválida para gerar a chave de acesso.")
        # Aceita "YYYYMM" ou "YYYY-MM-DD": ano com 2 dígitos + mês.
        aamm = digitos_data[2:4] + digitos_data[4:6]
    cnpj_limpo = _so_digitos(cnpj)
    if len(cnpj_limpo) != 14:
        raise ValueError("CNPJ do emitente deve ter 14 dígitos.")
    codigo_uf = CODIGOS_UF.get(str(uf).upper(), "33")
    base = (
        codigo_uf
        + aamm
        + cnpj_limpo
        + str(modelo).zfill(2)
        + str(serie).zfill(3)
        + str(numero).zfill(9)
        + "1"  # tpEmis: 1 = emissão normal
        + str(cnf).zfill(8)
    )
    if len(base) != 43:
        raise ValueError("Não foi possível montar a chave de acesso (43 dígitos).")
    return base + _digito_verificador_mod11(base)


def _esc(texto) -> str:
    """Escapa texto para uso dentro do XML."""
    return (
        str(texto or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


class NFeProvider:
    """Interface (ABC informal) de um provedor de NFC-e."""

    def emitir(self, venda, emitente, ambiente) -> dict:
        """Emite a NFC-e da venda. Retorna dict com numero, serie, chave, xml,
        status e danfe_text."""
        raise NotImplementedError

    def consultar(self, chave) -> dict:
        """Consulta a situação de uma chave de acesso."""
        raise NotImplementedError

    def cancelar(self, chave, justificativa) -> dict:
        """Cancela a NFC-e da chave informada."""
        raise NotImplementedError

    def inutilizar(self, numero, justificativa) -> dict:
        """Inutiliza um número de NFC-e (não utilizado)."""
        raise NotImplementedError


class DemoNFeProvider(NFeProvider):
    """Provedor de NFC-e de DEMONSTRAÇÃO (sem valor fiscal).

    Gera chave de acesso de 44 dígitos DETERMINÍSTICA a partir de
    (cnpj, número, série, data): os mesmos dados geram sempre a mesma chave,
    sem aleatoriedade que quebre testes. O XML tem estrutura válida (tags
    nfeProc/NFe/infNFe, itens, totais e emitente) e carrega o comentário
    ``<!-- DEMONSTRACAO - SEM VALOR FISCAL -->``. O DANFE em texto traz
    "DOCUMENTO SEM VALOR FISCAL — DEMONSTRAÇÃO". O status é 'demonstracao'.

    Consultas, cancelamentos e inutilizações funcionam em memória (dict) e
    retornam mensagens coerentes — nada é enviado à SEFAZ.
    """

    def __init__(self):
        self._docs = {}          # chave -> dict do documento emitido
        self._inutilizados = {}  # numero -> justificativa

    # -- emissão ---------------------------------------------------------
    def emitir(self, venda, emitente, ambiente) -> dict:
        venda = venda or {}
        emitente = emitente or {}
        numero = int(venda.get("numero") or venda.get("nfce_numero") or 1)
        serie = int(venda.get("serie") or 1)
        data = venda.get("created_at") or venda.get("data") or datetime.now()
        cnpj = _so_digitos(emitente.get("cnpj", "")) or "00000000000000"
        # cNF determinístico a partir de (cnpj, serie, numero).
        semente = hashlib.sha256(f"{cnpj}|{serie}|{numero}".encode()).hexdigest()
        cnf = int(semente[:8], 16) % 100000000
        chave = gerar_chave_acesso(cnpj, serie, numero, data, cnf,
                                   modelo="65", uf=emitente.get("uf", "RJ"))
        total = round(float(venda.get("total", 0) or 0), 2)
        itens = venda.get("items", []) or []
        doc = {
            "numero": numero,
            "serie": serie,
            "chave": chave,
            "xml": self._montar_xml(venda, emitente, ambiente, numero, serie,
                                    chave, total, itens),
            "status": "demonstracao",
            "ambiente": ambiente,
            "total": total,
            "emitente": dict(emitente),
            "itens": itens,
        }
        if format_danfe_text is not None:
            doc["danfe_text"] = format_danfe_text(doc)
        else:
            doc["danfe_text"] = (
                "DANFE SIMPLIFICADO - NFC-e\n"
                f"DOCUMENTO SEM VALOR FISCAL — {AVISO_DEMONSTRACAO}\n"
                f"NFC-e nº {numero}  Série {serie}\nChave: {chave}\n"
                f"TOTAL: R$ {total:.2f}\n"
            )
        self._docs[chave] = doc
        return dict(doc)

    def _montar_xml(self, venda, emitente, ambiente, numero, serie, chave,
                    total, itens) -> str:
        data = venda.get("created_at") or venda.get("data") or datetime.now()
        if isinstance(data, datetime):
            dh_emissao = data.strftime("%Y-%m-%dT%H:%M:%S-03:00")
        else:
            dh_emissao = str(data)
        linhas_itens = []
        for i, item in enumerate(itens, start=1):
            nome = (
                item.get("name") or item.get("product_name")
                or f"Produto {item.get('product_id', '')}"
            )
            qty = float(item.get("qty", 0) or 0)
            unit = float(item.get("unit_price", 0) or 0)
            total_item = float(item.get("total", qty * unit) or 0)
            linhas_itens.append(
                f'    <det nItem="{i}"><prod><cProd>{_esc(item.get("product_id", i))}'
                f"</cProd><xProd>{_esc(nome)}</xProd>"
                f"<qCom>{qty:.3f}</qCom><vUnCom>{unit:.2f}</vUnCom>"
                f"<vProd>{total_item:.2f}</vProd></prod></det>"
            )
        itens_xml = "\n".join(linhas_itens)
        return (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f"<!-- DEMONSTRACAO - SEM VALOR FISCAL -->\n"
            f"<nfeProc versao=\"4.00\" xmlns=\"http://www.portalfiscal.inf.br/nfe\">\n"
            f"  <NFe><infNFe Id=\"NFe{chave}\" versao=\"4.00\">\n"
            f"    <ide><cUF>{CODIGOS_UF.get(str(emitente.get('uf', 'RJ')).upper(), '33')}</cUF>"
            f"<mod>65</mod><serie>{serie}</serie><nNF>{numero}</nNF>"
            f"<dhEmi>{_esc(dh_emissao)}</dhEmi><tpAmb>{1 if ambiente == 'producao' else 2}</tpAmb>"
            f"<tpEmis>1</tpEmis></ide>\n"
            f"    <emit><CNPJ>{_so_digitos(emitente.get('cnpj', ''))}</CNPJ>"
            f"<xNome>{_esc(emitente.get('nome', 'Garcia Rações'))}</xNome>"
            f"<IE>{_esc(emitente.get('ie', ''))}</IE>"
            f"<enderEmit><xLgr>{_esc(emitente.get('endereco', ''))}</xLgr>"
            f"<UF>{_esc(emitente.get('uf', 'RJ'))}</UF></enderEmit></emit>\n"
            f"{itens_xml}\n"
            f"    <total><ICMSTot><vNF>{total:.2f}</vNF>"
            f"<vProd>{total:.2f}</vProd></ICMSTot></total>\n"
            f"    <infAdic><infCpl>{AVISO_DEMONSTRACAO}</infCpl></infAdic>\n"
            f"  </infNFe></NFe>\n"
            f"</nfeProc>\n"
        )

    # -- consulta / cancelamento / inutilização (em memória) ------------
    def consultar(self, chave) -> dict:
        chave = _so_digitos(chave)
        doc = self._docs.get(chave)
        if doc is None:
            return {
                "chave": chave,
                "status": "nao_encontrada",
                "message": "Chave não encontrada (demonstração — nada enviado à SEFAZ).",
            }
        return {
            "chave": chave,
            "status": doc["status"],
            "numero": doc["numero"],
            "serie": doc["serie"],
            "message": f"NFC-e nº {doc['numero']} — {AVISO_DEMONSTRACAO}.",
        }

    def cancelar(self, chave, justificativa) -> dict:
        chave = _so_digitos(chave)
        doc = self._docs.get(chave)
        if doc is None:
            return {
                "chave": chave,
                "status": "nao_encontrada",
                "message": "Chave não encontrada; nada a cancelar (demonstração).",
            }
        if doc["status"] == "cancelada":
            return {
                "chave": chave,
                "status": "cancelada",
                "message": f"NFC-e nº {doc['numero']} já estava cancelada (demonstração).",
            }
        doc["status"] = "cancelada"
        return {
            "chave": chave,
            "status": "cancelada",
            "message": (
                f"NFC-e nº {doc['numero']} cancelada (demonstração). "
                f"Justificativa: {justificativa}"
            ),
        }

    def inutilizar(self, numero, justificativa) -> dict:
        numero = int(numero)
        if numero in self._inutilizados:
            return {
                "numero": numero,
                "status": "inutilizada",
                "message": f"Número {numero} já estava inutilizado (demonstração).",
            }
        self._inutilizados[numero] = justificativa
        return {
            "numero": numero,
            "status": "inutilizada",
            "message": (
                f"Número {numero} inutilizado (demonstração). "
                f"Justificativa: {justificativa}"
            ),
        }


def get_nfce_provider(settings) -> NFeProvider:
    """Devolve o provedor de NFC-e.

    Por enquanto, sempre ``DemoNFeProvider`` (demonstração, sem valor fiscal).
    Para plugar a emissão real, ver o docstring no topo deste módulo: criar
    uma subclasse de ``NFeProvider`` com ``pynfe`` + certificado A1 e
    devolvê-la aqui quando houver certificado configurado e ambiente de
    produção.
    """
    return DemoNFeProvider()
