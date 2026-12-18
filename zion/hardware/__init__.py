"""Hardware do Zion System: balança, impressora de cupom e TEF.

Imports de ``pyserial`` e ``python-escpos`` são opcionais dentro de cada
submódulo — o app abre sem hardware e sem essas libs instaladas.
"""

from zion.hardware.scale import get_scale, Scale, SimulatedScale, SerialScale
from zion.hardware.printer import get_printer, ReceiptPrinter
from zion.hardware.tef import get_tef_provider, TEFProvider, MockTEF

__all__ = [
    "get_scale",
    "Scale",
    "SimulatedScale",
    "SerialScale",
    "get_printer",
    "ReceiptPrinter",
    "get_tef_provider",
    "TEFProvider",
    "MockTEF",
]
