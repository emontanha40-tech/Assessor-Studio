"""Agente Gerente de Missões & Produto (PM IA) — Connect.

Transforma qualquer ideia de produto (site, app, automação, SaaS ou curso)
em um Plano de Missão completo com Squad, Estimativa de Custo/Horas,
Blocos de Execução Contínua e Gate de Teste Real apenas no final.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

MISSIONS_DIR = Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio/data/missions")

SQUAD_BY_TYPE: dict[str, list[str]] = {
    "website": ["Arquiteto Matrix", "Diretor de Arte", "Copywriter de Conversão", "Engenheiro Frontend & Motion", "QA Visual"],
    "app": ["Arquiteto Matrix", "Especialista Mobile & MCP", "Engenheiro Backend & APIs", "Engenheiro Frontend & Motion", "Guardião QA"],
    "automacao": ["Arquiteto Matrix", "Especialista Mobile & MCP", "Engenheiro Backend & APIs", "Agente de Disparos & Campanhas", "Guardião QA"],
    "saas": ["Arquiteto Matrix", "Engenheiro Backend & APIs", "Engenheiro Frontend & Motion", "Contador & Emissor NF-e", "Advogado Corporativo IA", "Guardião QA"],
    "curso": ["Diretor de Marketing & Growth", "Copywriter de Conversão", "Diretor de Arte", "Produtor de Mídia IA", "Atendimento & SDR 24h"],
}

COST_ESTIMATE_BY_TYPE: dict[str, dict[str, Any]] = {
    "website": {"horas_est": 3, "custo_ia_usd": 0.45, "precisa_humano": "Aprovação visual final + domínio/WhatsApp real"},
    "app": {"horas_est": 8, "custo_ia_usd": 1.20, "precisa_humano": "Validação no iPhone + credenciais de produção"},
    "automacao": {"horas_est": 4, "custo_ia_usd": 0.60, "precisa_humano": "Chaves de API/Webhook no .env"},
    "saas": {"horas_est": 14, "custo_ia_usd": 2.40, "precisa_humano": "Revisão de contrato/preço + chaves fiscais/pagamento"},
    "curso": {"horas_est": 5, "custo_ia_usd": 0.80, "precisa_humano": "Gravação/validação final do conteúdo"},
}


def plan_mission(data: dict[str, Any]) -> dict[str, Any]:
    """Cria e persiste um Plano de Missão estruturado pronto para execução contínua."""
    MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    nome = str(data.get("nome") or "Novo Produto Connect").strip()
    tipo = str(data.get("tipo") or "website").strip().lower()
    if tipo not in SQUAD_BY_TYPE:
        tipo = "website"
    descricao = str(data.get("descricao") or f"Criação completa de {nome}").strip()

    squad = SQUAD_BY_TYPE[tipo]
    est = COST_ESTIMATE_BY_TYPE[tipo]
    ts = int(time.time())
    safe_slug = "".join(c for c in nome.lower() if c.isalnum() or c in ("-", "_"))[:32] or "missao"

    missoes = [
        {"id": "M1", "titulo": "Arquitetura, Tokens & Estrutura Base", "responsavel": squad[0], "modo": "autonomo_sandbox", "status": "pendente"},
        {"id": "M2", "titulo": "Construção Principal (Core + Visual/Copy)", "responsavel": squad[1], "modo": "autonomo_sandbox", "status": "pendente"},
        {"id": "M3", "titulo": "Integrações & Automação Contínua", "responsavel": squad[min(2, len(squad) - 1)], "modo": "autonomo_sandbox", "status": "pendente"},
        {"id": "M4", "titulo": "QA Automatizado (Playwright + Testes) — Poupa Tempo Humano", "responsavel": squad[-1], "modo": "autonomo_qa", "status": "pendente"},
        {"id": "M5", "titulo": "Homologação Real Final com Eduardo & Publicação", "responsavel": "Eduardo + Assessor Sênior", "modo": "gate_humano_final", "status": "pendente"},
    ]

    plan = {
        "ok": True,
        "mission_id": f"{safe_slug}_{ts}",
        "nome": nome,
        "tipo": tipo,
        "descricao": descricao,
        "squad": squad,
        "total_agentes": len(squad),
        "estimativa": est,
        "missoes": missoes,
        "criado_em": ts,
    }
    dest = MISSIONS_DIR / f"{plan['mission_id']}.json"
    dest.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    plan["arquivo"] = str(dest)
    return plan
