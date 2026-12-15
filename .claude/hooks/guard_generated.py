"""
Hook PreToolUse: bloqueia a edição manual de arquivo gerado.

Hoje o único é o ``uv.lock``: editá-lo sem o uv corrompe o grafo de dependências, e o ``uv lock``
seguinte desfaz a edição. Em violação, o hook sai com código 2 e escreve a orientação no stderr; o
Claude Code a devolve ao agente, que segue o caminho certo. Só protege arquivo do projeto: um
``uv.lock`` de outra pasta não é assunto deste hook.

As mensagens são ASCII de propósito: o hook roda com o ``python3`` do sistema, cujo stderr no
Windows usa a página de código local, e um acento chegaria trocado.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from types import MappingProxyType

from projeto import relativo_ao_projeto

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# Caminho relativo à raiz, em minúsculas e com "/", e a orientação de como atualizá-lo.
PROTEGIDOS: Mapping[str, str] = MappingProxyType(
    {"uv.lock": "use uv lock, uv add ou uv remove; nunca edite o uv.lock a mao."}
)

# O código que faz o Claude Code bloquear a ferramenta e devolver o stderr ao agente.
_BLOQUEAR = 2


# ---------------------------------------------------------------------------
# Hook
# ---------------------------------------------------------------------------


def main() -> None:
    """Lê o evento no stdin e sai com 2 se o alvo for um arquivo gerado do projeto."""
    try:
        evento = json.load(sys.stdin)
    except ValueError:
        return  # entrada inválida: não bloqueia

    caminho = (evento.get("tool_input") or {}).get("file_path", "")
    if not caminho:
        return
    relativo = relativo_ao_projeto(caminho)
    if relativo is None:
        return  # arquivo de fora do projeto

    # Em minúsculas: no Windows e no macOS, `UV.LOCK` é o mesmo arquivo.
    alvo = relativo.lower()
    orientacao = PROTEGIDOS.get(alvo)
    if orientacao is not None:
        sys.stderr.write(f"Edicao bloqueada: '{alvo}' e um arquivo gerado. {orientacao}")
        sys.exit(_BLOQUEAR)


if __name__ == "__main__":
    main()
