"""
Fixtures compartilhadas pelos testes.

Registra a ``executor_falso`` de ``tests/falsos.py``, que troca os processos reais por falsos
programáveis.
"""

from __future__ import annotations

from falsos import executor_falso as executor_falso
