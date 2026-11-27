import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.block_queue import split_into_blocks


def test_short_prompt_not_split():
    assert split_into_blocks("Corrija o botão de enviar no iPhone") == []


def test_mega_prompt_splits_into_blocks():
    mega = (
        "Fatia 11 — Evolução completa do Studio Visual Pro com foco em qualidade editorial "
        "e automação ponta a ponta para todos os templates gerados pelo motor principal. "
        + ("Detalhes gerais de contexto do projeto e padrões obrigatórios. " * 8)
        + "\n1. Constituição Visual e Motion: criar camada padrão obrigatória com header flutuante, "
        "tipografia editorial e animações suaves em todos os templates web gerados.\n"
        + "2. Expansão do Catálogo: adicionar Lower Third transparente, Tela de Boas-Vindas "
        "e 5 direções de arte distintas na etapa 1 do fluxo.\n"
        + "3. Agente de Homologação E2E: criar script Playwright que valida o ZIP, resoluções Retina "
        "e salva o relatório final com screenshots reais."
    )
    blocks = split_into_blocks(mega)
    assert len(blocks) == 3
    assert blocks[0]["index"] == 1 and blocks[0]["total"] == 3
    assert "Constituição Visual" in blocks[0]["title"]
    assert "Expansão do Catálogo" in blocks[1]["title"]
    assert "Agente de Homologação" in blocks[2]["title"]
