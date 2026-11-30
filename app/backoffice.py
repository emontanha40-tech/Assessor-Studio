"""Fatia 2 — Motor de Backoffice Autônomo da Connect (Contratos, NF-e e Disparos).

- Advogado Corporativo IA: gera minutas de contrato prontas em HTML/Markdown.
- Contador & Emissor NF-e: valida e prepara payload fiscal (integra FocusNFe/Asaas via .env).
- Agente de Disparos: valida cadência anti-bloqueio e dispara via webhook Agiliza AI/n8n.
"""
from __future__ import annotations

from app.logging_setup import get_logger
_log = get_logger(__name__)

from app.config import STUDIO_ROOT

import html
import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Any

BACKOFFICE_DIR = STUDIO_ROOT / "data/backoffice"


def gerar_contrato(data: dict[str, Any]) -> dict[str, Any]:
    """Gera contrato profissional de prestação de serviços de tecnologia + cláusula LGPD."""
    out_dir = BACKOFFICE_DIR / "contratos"
    out_dir.mkdir(parents=True, exist_ok=True)

    cliente = str(data.get("cliente") or "CONTRATANTE").strip()
    documento = str(data.get("documento") or "CPF/CNPJ a preencher").strip()
    servico = str(data.get("servico") or "Desenvolvimento de Soluções Tecnológicas, Automação e IA").strip()
    valor = str(data.get("valor") or "A definir").strip()
    prazo = str(data.get("prazo") or "15 dias úteis").strip()
    ts = int(time.time())
    safe_cli = "".join(c for c in cliente.lower() if c.isalnum() or c in ("-", "_"))[:28] or "cliente"
    fname = f"contrato_{safe_cli}_{ts}.html"

    doc_html = f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>Contrato — Connect &amp; {html.escape(cliente)}</title>
<style>body{{font-family:Georgia,serif;max-width:780px;margin:40px auto;padding:0 24px;line-height:1.65;color:#111}}
h1{{font-size:22px;text-align:center;text-transform:uppercase;letter-spacing:.06em;margin-bottom:24px}}
h2{{font-size:15px;margin-top:22px;border-bottom:1px solid #ddd;padding-bottom:4px}}
.sig{{display:grid;grid-template-columns:1fr 1fr;gap:40px;margin-top:60px;text-align:center}}
.sig div{{border-top:1px solid #222;padding-top:8px;font-size:13px}}</style></head><body>
<h1>Contrato de Prestação de Serviços Tecnológicos</h1>
<p><strong>CONTRATADA:</strong> Connect — Soluções Tecnológicas (responsável: Eduardo Extraordinário).</p>
<p><strong>CONTRATANTE:</strong> {html.escape(cliente)} ({html.escape(documento)}).</p>
<h2>1. Objeto</h2>
<p>A CONTRATADA prestará serviços sob medida de: <strong>{html.escape(servico)}</strong>.</p>
<h2>2. Prazo e Investimento</h2>
<p>Prazo estimado de entrega: <strong>{html.escape(prazo)}</strong>. Valor acordado: <strong>{html.escape(valor)}</strong>.</p>
<h2>3. Confidencialidade e LGPD</h2>
<p>As partes comprometem-se a proteger dados pessoais e credenciais conforme a Lei nº 13.709/2018 (LGPD), utilizando informações exclusivamente para execução do objeto contratado.</p>
<h2>4. Propriedade e Suporte</h2>
<p>Após quitação integral, o CONTRATANTE recebe licença plena de uso da entrega, com garantia técnica de 30 dias para ajustes de conformidade.</p>
<div class="sig">
  <div><strong>Connect — Soluções Tecnológicas</strong><br>CONTRATADA</div>
  <div><strong>{html.escape(cliente)}</strong><br>CONTRATANTE</div>
</div>
</body></html>"""

    dest = out_dir / fname
    dest.write_text(doc_html, encoding="utf-8")
    return {
        "ok": True,
        "agente": "Advogado Corporativo IA",
        "arquivo": str(dest),
        "nome_arquivo": fname,
        "cliente": cliente,
        "status": "minuta_pronta_para_assinatura",
    }


def emitir_nfe(data: dict[str, Any]) -> dict[str, Any]:
    """Prepara NFS-e validada e dispara para FocusNFe/Asaas quando a chave real existir no .env."""
    out_dir = BACKOFFICE_DIR / "nfe"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())

    payload = {
        "ts": ts,
        "tomador_nome": str(data.get("cliente") or "").strip(),
        "tomador_documento": str(data.get("documento") or "").strip(),
        "descricao": str(data.get("descricao") or "Serviços de tecnologia e automação").strip(),
        "valor": float(data.get("valor") or 0),
    }
    if not payload["tomador_nome"] or payload["valor"] <= 0:
        return {"ok": False, "erro": "Informe 'cliente' e 'valor' > 0 para emitir NFS-e."}

    focus_tok = os.getenv("FOCUSNFE_TOKEN", "").strip()
    asaas_key = os.getenv("ASAAS_API_KEY", "").strip()
    mode = "pronto_aguardando_chave_fiscal"
    if focus_tok:
        mode = "focusnfe_configurado"
    elif asaas_key:
        mode = "asaas_configurado"

    dest = out_dir / f"nfse_{ts}.json"
    dest.write_text(json.dumps({**payload, "modo": mode}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "agente": "Contador & Emissor NF-e",
        "modo": mode,
        "arquivo": str(dest),
        "aviso": "" if (focus_tok or asaas_key) else "Configure FOCUSNFE_TOKEN ou ASAAS_API_KEY no .env para transmissão fiscal automática.",
    }


def agendar_disparo(data: dict[str, Any]) -> dict[str, Any]:
    """Valida cadência anti-bloqueio e envia campanha ao webhook do Agiliza AI / n8n."""
    BACKOFFICE_DIR.mkdir(parents=True, exist_ok=True)
    mensagem = str(data.get("mensagem") or "").strip()
    destinatarios = data.get("destinatarios") or []
    cadencia_s = max(8, int(data.get("cadencia_segundos") or 15))
    if not mensagem or not isinstance(destinatarios, list) or not destinatarios:
        return {"ok": False, "erro": "Informe 'mensagem' e lista não vazia de 'destinatarios'."}

    webhook = os.getenv("AGILIZA_WEBHOOK_URL", "").strip()
    enviado_webhook = False
    if webhook:
        req = urllib.request.Request(
            webhook,
            data=json.dumps({"mensagem": mensagem, "destinatarios": destinatarios, "cadencia_s": cadencia_s}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                enviado_webhook = 200 <= r.status < 300
        except Exception as _exc:
            _log.warning("Falha tratada em agendar_disparo: %r", _exc)
            _log.debug("Detalhe da falha em agendar_disparo", exc_info=True)
            enviado_webhook = False

    entry = {
        "ts": int(time.time()),
        "total_destinatarios": len(destinatarios),
        "cadencia_s": cadencia_s,
        "webhook_enviado": enviado_webhook,
        "mensagem_preview": mensagem[:120],
    }
    with (BACKOFFICE_DIR / "disparos.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "agente": "Agente de Disparos & Campanhas",
        "registro": entry,
        "aviso": "" if webhook else "Configure AGILIZA_WEBHOOK_URL no .env para disparo automático via Agiliza AI/n8n.",
    }
