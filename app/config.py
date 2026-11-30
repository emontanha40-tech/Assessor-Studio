"""Configuração central de caminhos do Assessor-Studio.

Todos os valores têm padrão igual ao do servidor atual, mas podem ser trocados por
variáveis de ambiente (sem editar o código):

- ``STUDIO_PROJECTS_ROOT``: pasta onde ficam todos os projetos Connect.
- ``STUDIO_PROJECTS_ROOT_ESPOSA``: pasta de projetos do segundo usuário.
- ``ASSESSOR_ROOT``: pasta da biblioteca ``Assessor-Programacao``.
"""

from __future__ import annotations

import os
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parent.parent

PROJECTS_ROOT = Path(os.getenv("STUDIO_PROJECTS_ROOT", "/home/ubuntu/workspaces/Projetos"))
PROJECTS_ROOT_ESPOSA = Path(os.getenv("STUDIO_PROJECTS_ROOT_ESPOSA", "/home/ubuntu/workspaces/Projetos-Esposa"))
ASSESSOR_ROOT = Path(os.getenv("ASSESSOR_ROOT", str(PROJECTS_ROOT / "Assessor-Programacao")))
