"""Balança (leitura de peso) do Zion System.

Suporta dois modos:
- ``simulada``: peso digitado/configurado no app (sem hardware).
- ``serial``: balança real ligada por porta serial (pyserial — import opcional).

O import de ``pyserial`` é opcional: sem a lib instalada, ``SerialScale``
existe normalmente, mas ``is_available()`` retorna False e ``read_weight()``
retorna None, e o app continua abrindo sem hardware.
"""

import re
import time

try:
    import serial  # pyserial (opcional)
except ImportError:  # pragma: no cover - ambiente sem hardware
    serial = None

# Linha típica de balança: dígitos, ponto ou vírgula decimal, opcionalmente
# com sinal e unidade ("kg", "g"). Ex.: "+  1.250 kg", "ST,GS,  2.500kg", "2.5".
_RE_NUMERO = re.compile(r"[+-]?\d+(?:[.,]\d+)?")


def parse_weight_line(line: str) -> float | None:
    """Extrai o peso em kg de uma linha de balança.

    Exemplos:
        "+  1.250 kg"      -> 1.25
        "ST,GS,  2.500kg"  -> 2.5
        "2.5"              -> 2.5
        "1,250 kg"         -> 1.25 (vírgula decimal, padrão pt-BR)
        "peso: 0.750"      -> 0.75

    Retorna None se a linha não contiver um peso válido (vazia, texto de erro
    como "OL"/"ER", peso negativo ou zero negativo).
    """
    if not line:
        return None
    texto = str(line).strip()
    if not texto:
        return None
    # Códigos de erro comuns de balança (sobrecarga, instável, erro).
    if re.search(r"\b(OL|OVER|ER|ERR|ERROR)\b", texto.upper()):
        return None
    numeros = _RE_NUMERO.findall(texto)
    if not numeros:
        return None
    # O peso é o último número da linha (antes dele podem vir códigos de
    # status como "ST,GS" — que não têm dígitos — ou contadores).
    bruto = numeros[-1].replace(",", ".")
    try:
        peso = float(bruto)
    except ValueError:
        return None
    if peso < 0:
        return None
    return round(peso, 3)


class Scale:
    """Interface (ABC informal) de uma balança."""

    def read_weight(self) -> float | None:
        """Lê o peso atual em kg. Retorna None se não for possível ler."""
        raise NotImplementedError

    def is_available(self) -> bool:
        """True se a balança está disponível para leitura."""
        raise NotImplementedError


class SimulatedScale(Scale):
    """Balança simulada: o peso é configurado pelo operador no app.

    Útil para demonstração, testes e operação sem balança física.
    """

    def __init__(self, weight: float = 1.0):
        self._weight = float(weight)

    def set_weight(self, w) -> None:
        """Define o peso (kg) que ``read_weight`` vai devolver."""
        try:
            self._weight = float(w)
        except (TypeError, ValueError):
            raise ValueError("Peso inválido: informe um número em kg.")

    def read_weight(self) -> float | None:
        return round(self._weight, 3)

    def is_available(self) -> bool:
        return True


class SerialScale(Scale):
    """Balança real ligada por porta serial (pyserial).

    Lê linhas até encontrar um peso estável — duas leituras iguais seguidas —
    ou até estourar o timeout. Sem pyserial instalado, a balança fica
    indisponível (``is_available()`` False, ``read_weight()`` None).
    """

    def __init__(self, port, baud: int = 9600, timeout: float = 2):
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self._serial = None

    def _abrir(self):
        """Abre a porta serial (lazy). Retorna a conexão ou None."""
        if serial is None:
            return None
        if self._serial is not None:
            return self._serial
        try:
            self._serial = serial.Serial(
                self.port, self.baud, timeout=self.timeout
            )
            return self._serial
        except Exception:
            self._serial = None
            return None

    def is_available(self) -> bool:
        """True se o pyserial existe e a porta abre."""
        if serial is None:
            return False
        return self._abrir() is not None

    def read_weight(self) -> float | None:
        """Lê o peso estável (duas leituras iguais seguidas) ou None no timeout."""
        conexao = self._abrir()
        if conexao is None:
            return None
        anterior = None
        fim = time.monotonic() + self.timeout
        while time.monotonic() < fim:
            try:
                linha = conexao.readline()
            except Exception:
                return None
            if not linha:
                continue
            peso = parse_weight_line(linha.decode("ascii", errors="ignore"))
            if peso is None:
                continue
            if anterior is not None and peso == anterior:
                return peso
            anterior = peso
        return None

    def close(self) -> None:
        """Fecha a porta serial, se aberta."""
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None


def get_scale(settings: dict) -> Scale:
    """Cria a balança conforme as configurações.

    ``settings['scale']['mode']``: 'simulada' -> SimulatedScale;
    'serial' -> SerialScale(port, baud). Qualquer outro valor cai em simulada.
    """
    cfg = (settings or {}).get("scale", {}) or {}
    modo = str(cfg.get("mode", "simulada")).lower()
    if modo == "serial":
        return SerialScale(
            cfg.get("port", "COM3"),
            baud=int(cfg.get("baud", 9600)),
            timeout=2,
        )
    return SimulatedScale()
