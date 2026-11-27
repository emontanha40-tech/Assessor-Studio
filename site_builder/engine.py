"""Motor Criador de Websites — Fatia 1 (Core Modular + QA Visual).

Compila um briefing estruturado em um site cinematográfico completo
(HTML + CSS + JS com GSAP, ScrollTrigger e Lenis calibrado),
copiando assets reais e executando auditoria técnica automática.
"""
from __future__ import annotations

import html
import json
import shutil
import subprocess
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

SCROLL_PRESETS: dict[str, dict[str, Any]] = {
    "suave": {"lerp": 0.05, "wheel": 0.68, "touch": 0.62, "scrub": 1.6, "pin_dev": 240, "pin_diff": 200, "pin_mult": 2.2},
    "equilibrado": {"lerp": 0.075, "wheel": 0.85, "touch": 0.88, "scrub": 1.0, "pin_dev": 180, "pin_diff": 160, "pin_mult": 1.8},
    "dinamico": {"lerp": 0.1, "wheel": 1.0, "touch": 1.05, "scrub": 0.6, "pin_dev": 130, "pin_diff": 120, "pin_mult": 1.4},
}

TEMPLATES: dict[str, dict[str, Any]] = {
    "tech-cinematografico": {
        "nome": "Tech Cinematográfico",
        "desc": "Obsidiana + Azul Elétrico + Ciano Neon (estilo Connect / Apple)",
        "paleta": {"bg": "#03050c", "ac": "#2f7bff", "ac2": "#00e5ff", "ac3": "#8b5cf6", "ok": "#10f5a0"},
    },
    "editorial-clean": {
        "nome": "Editorial Luxo",
        "desc": "Grafite Profundo + Dourado Champagne (executivo, clínicas, marcas premium)",
        "paleta": {"bg": "#0b0c10", "ac": "#d4a359", "ac2": "#f3d59b", "ac3": "#8c6d3f", "ok": "#e6c27a"},
    },
    "comercial-conversao": {
        "nome": "Alta Conversão",
        "desc": "Midnight + Esmeralda + Índigo (vendas rápidas, SaaS e varejo)",
        "paleta": {"bg": "#070b14", "ac": "#6366f1", "ac2": "#38bdf8", "ac3": "#a855f7", "ok": "#10f5a0"},
    },
}

DEFAULT_MODULES = ["hero", "devices", "telao_cards", "workflow", "founder", "cta"]


@dataclass
class ProductItem:
    tag: str
    title: str
    description: str
    next_label: str = "→ Próximo"
    image_path: str = ""


@dataclass
class SiteBriefing:
    slug: str
    marca: str = "Connect"
    subtitulo_marca: str = "Soluções Tecnológicas"
    slogan: str = "Conectando você ao que há de melhor."
    subtitulo: str = "Automações, aplicativos, websites, CRM e MCP personalizado — criados sob medida para a sua necessidade real."
    whatsapp_url: str = "https://wa.me/5500000000000?text=Ol%C3%A1%2C%20vim%20pelo%20site"
    ritmo_scroll: str = "equilibrado"
    modelo: str = "tech-cinematografico"
    paleta: dict[str, str] = field(default_factory=lambda: {
        "bg": "#03050c",
        "ac": "#2f7bff",
        "ac2": "#00e5ff",
        "ac3": "#8b5cf6",
        "ok": "#10f5a0",
    })
    logo_path: str = ""
    devices_image: str = ""
    telao_image: str = ""
    founder_photo: str = ""
    founder_name: str = "Eduardo Extraordinário"
    founder_role: str = "Criador da Connect"
    founder_bio: str = "Lidera projetos sob medida de automação, aplicativos, CRM e MCP personalizado para transformar operações reais."
    modulos_ativos: list[str] = field(default_factory=lambda: list(DEFAULT_MODULES))
    produtos: list[dict[str, str]] = field(default_factory=lambda: [
        {"tag": "01 · APP & AUTOMAÇÃO", "title": "Agiliza AI", "description": "Seu WhatsApp vendendo e agendando no piloto automático 24h.", "next_label": "→ PixCard", "image_path": ""},
        {"tag": "02 · PAGAMENTOS", "title": "PixCard", "description": "Cobrou, aproximou, caiu na conta com experiência moderna.", "next_label": "→ Assessor Studio", "image_path": ""},
        {"tag": "03 · MCP MOBILE", "title": "Assessor Studio", "description": "Um toque no iPhone e toda sua operação sincronizada no MacBook.", "next_label": "→ CRM & Web", "image_path": ""},
        {"tag": "04 · PRESENÇA & CRM", "title": "Websites & CRM", "description": "Tecnologia real que domina a rua e converte clientes todo dia.", "next_label": "↓ Sua Automação", "image_path": ""},
    ])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SiteBriefing":
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid}
        if "slug" not in filtered or not str(filtered["slug"]).strip():
            filtered["slug"] = "site-gerado"
        modelo = filtered.get("modelo", "tech-cinematografico")
        if modelo in TEMPLATES and "paleta" not in filtered:
            filtered["paleta"] = dict(TEMPLATES[modelo]["paleta"])
        return cls(**filtered)


def _copy_asset(src_path: str, assets_dir: Path, fallback_name: str) -> str:
    if not src_path:
        return ""
    p = Path(src_path)
    if not p.is_file():
        return ""
    dest = assets_dir / (p.name or fallback_name)
    shutil.copy2(p, dest)
    return f"assets/{dest.name}"


def _esc(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def build_site(briefing: SiteBriefing, output_dir: str | Path) -> dict[str, Any]:
    """Compila o briefing em um site completo (HTML/CSS/JS + assets)."""
    out = Path(output_dir)
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    preset = SCROLL_PRESETS.get(briefing.ritmo_scroll, SCROLL_PRESETS["equilibrado"])
    mods = [m for m in briefing.modulos_ativos if m in DEFAULT_MODULES] or list(DEFAULT_MODULES)

    logo_rel = _copy_asset(briefing.logo_path, assets_dir, "logo.jpg")
    devices_rel = _copy_asset(briefing.devices_image, assets_dir, "devices.jpg")
    telao_rel = _copy_asset(briefing.telao_image, assets_dir, "telao.jpg")
    founder_rel = _copy_asset(briefing.founder_photo, assets_dir, "founder.jpg")

    products_rendered: list[str] = []
    for idx, prod in enumerate(briefing.produtos):
        p_img = _copy_asset(prod.get("image_path", ""), assets_dir, f"prod-{idx+1}.jpg")
        media_html = f'<div class="card-media"><img src="{_esc(p_img)}" alt="{_esc(prod.get("title", ""))}"></div>' if p_img else ""
        active_cls = " is-active" if idx == 0 else ""
        products_rendered.append(
            f'<article class="card{active_cls}" data-step="{idx}">'
            f'<div class="card-node"></div>{media_html}'
            f'<span class="num">{_esc(prod.get("tag", f"0{idx+1}"))}</span>'
            f'<h3>{_esc(prod.get("title", ""))}</h3>'
            f'<p>{_esc(prod.get("description", ""))}</p>'
            f'<div class="card-link">{_esc(prod.get("next_label", "→ Próximo"))}</div>'
            f'</article>'
        )

    sections_html: list[str] = []
    chap_ids: list[str] = []

    if "hero" in mods:
        chap_ids.append("#hero")
        logo_block = f'<div class="hero-logo-wrap"><img class="hero-logo logo-clean" src="{_esc(logo_rel)}" alt="{_esc(briefing.marca)}"></div>' if logo_rel else ""
        sections_html.append(f"""
  <section class="scene hero" id="hero">
    <div class="glow g1"></div><div class="glow g2"></div>
    <div class="hero-in">
      {logo_block}
      <p class="eyebrow">{_esc(briefing.subtitulo_marca)}</p>
      <h1><span class="ln"><i>{_esc(briefing.slogan)}</i></span></h1>
      <p class="sub">{_esc(briefing.subtitulo)}</p>
      <div class="hint"><span class="hint-line"></span>role para explorar</div>
    </div>
  </section>""")

    if "devices" in mods:
        chap_ids.append("#devices")
        dev_img = f'<img class="real-device-img" src="{_esc(devices_rel)}" alt="Ecossistema {_esc(briefing.marca)}">' if devices_rel else '<div class="real-device-placeholder">MacBook Air ↔ MCP ↔ iPhone</div>'
        sections_html.append(f"""
  <section class="scene devices" id="devices">
    <div class="pin dev-pin">
      <div class="layer l-back"></div>
      <div class="dev-wrap">
        <div class="dev-head">
          <p class="eyebrow">Real + Digital em Tempo Real</p>
          <h2 class="sec-t">Do <em>MacBook Air</em> ao seu <em>iPhone</em></h2>
        </div>
        <div class="real-device-stage" id="real-device-stage">
          {dev_img}
          <div class="hotspot hs-mac"><span class="hs-dot"></span><div class="hs-tag"><b>MacBook Air</b><small>CRM &amp; MCP Online</small></div></div>
          <div class="hotspot hs-ip"><span class="hs-dot ok"></span><div class="hs-tag"><b>iPhone</b><small>App &amp; Alertas</small></div></div>
        </div>
      </div>
    </div>
  </section>""")

    if "telao_cards" in mods:
        chap_ids.append("#feat")
        bg_telao = f'<img class="telao-bg" src="{_esc(telao_rel)}" alt="Telão {_esc(briefing.marca)}">' if telao_rel else ""
        sections_html.append(f"""
  <section class="scene feat" id="feat">
    <div class="pin feat-pin">
      {bg_telao}
      <div class="telao-vignette"></div>
      <div class="feat-head">
        <p class="eyebrow">Ecossistema Conectado</p>
        <h2 class="sec-t">Cada peça <em>conecta</em> na próxima</h2>
      </div>
      <div class="track-wrap telao-viewport">
        <div class="rail-line"><div class="rail-fill" id="rail-fill"></div></div>
        <div class="cards" id="cards-track">
          {''.join(products_rendered)}
        </div>
      </div>
    </div>
  </section>""")

    if "workflow" in mods:
        chap_ids.append("#diff")
        sections_html.append("""
  <section class="scene diff" id="diff">
    <div class="pin diff-pin">
      <div class="glow g3"></div>
      <div class="diff-wrap">
        <p class="eyebrow diff-eye">Personalizado para Você</p>
        <h2 class="diff-title"><span class="d-line d2">Sua necessidade real.</span><span class="d-line d3"><em>Sua automação.</em></span></h2>
        <div class="flow-board" id="flow-board">
          <div class="f-node fn-1 is-lit"><i>⚡</i><b>Sua Ideia</b><span>Demanda real</span></div>
          <div class="f-beam"><span class="f-pulse"></span></div>
          <div class="f-node fn-2"><i>🧠</i><b>Motor Connect</b><span>MCP + IA</span></div>
          <div class="f-beam"><span class="f-pulse d2p"></span></div>
          <div class="f-node fn-3"><i>📱</i><b>No Seu Bolso</b><span>App · CRM · Web</span></div>
        </div>
      </div>
    </div>
  </section>""")

    if "founder" in mods:
        chap_ids.append("#founder")
        f_img = f'<img class="founder-img" src="{_esc(founder_rel)}" alt="{_esc(briefing.founder_name)}">' if founder_rel else ""
        sections_html.append(f"""
  <section class="scene founder" id="founder">
    <div class="pin founder-pin">
      <div class="glow g2"></div>
      <div class="founder-grid">
        <div class="founder-3d" id="founder-3d">
          <div class="founder-ring"></div>
          <div class="founder-card">
            {f_img}
            <div class="founder-badge"><span class="badge-dot"></span><b>{_esc(briefing.founder_name)}</b><small>{_esc(briefing.founder_role)}</small></div>
          </div>
        </div>
        <div class="founder-copy">
          <p class="eyebrow">Quem Conecta Tudo</p>
          <h2 class="sec-t">Tecnologia feita por quem <em>entende</em> seu negócio</h2>
          <p class="founder-desc">{_esc(briefing.founder_bio)}</p>
        </div>
      </div>
    </div>
  </section>""")

    if "cta" in mods:
        chap_ids.append("#cta")
        sections_html.append(f"""
  <section class="scene cta" id="cta">
    <div class="rings" aria-hidden="true"><span class="ring r1"></span><span class="ring r2"></span><span class="ring r3"></span></div>
    <div class="glow g1"></div>
    <p class="eyebrow">{_esc(briefing.marca)} — {_esc(briefing.subtitulo_marca)}</p>
    <h2>{_esc(briefing.slogan)}</h2>
    <a class="btn magnetic" href="{_esc(briefing.whatsapp_url)}" target="_blank" rel="noopener"><span>Chamar no WhatsApp</span></a>
  </section>""")

    nav_brand = f'<img class="nav-logo logo-clean" src="{_esc(logo_rel)}" alt="{_esc(briefing.marca)}">' if logo_rel else f'<b>{_esc(briefing.marca.upper())}</b>'
    chaps_html = "".join(
        f'<button class="chap{" is-active" if i == 0 else ""}" data-target="{cid}"><span>0{i+1}</span></button>'
        for i, cid in enumerate(chap_ids)
    )

    index_html = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <title>{_esc(briefing.marca)} — {_esc(briefing.subtitulo_marca)}</title>
  <meta name="theme-color" content="{_esc(briefing.paleta.get('bg', '#03050c'))}">
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <canvas id="bg-canvas" aria-hidden="true"></canvas>
  <header class="nav">
    <a class="brand" href="#hero">{nav_brand}</a>
    <span class="nav-tag">{_esc(briefing.subtitulo_marca)}</span>
    <a class="nav-cta" href="#cta">Falar agora</a>
  </header>
  <div class="progress"></div>
  <nav class="chapters" aria-label="Capítulos">{chaps_html}</nav>
  {''.join(sections_html)}
  <a class="fab" href="{_esc(briefing.whatsapp_url)}" target="_blank" rel="noopener" aria-label="WhatsApp">💬</a>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/ScrollTrigger.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/lenis@1.1.13/dist/lenis.min.js"></script>
  <script src="app.js"></script>
</body>
</html>
"""

    p = briefing.paleta
    style_css = f"""/* Gerado pelo Motor Criador de Websites — Connect */
:root{{--bg:{p.get('bg','#03050c')};--ac:{p.get('ac','#2f7bff')};--ac2:{p.get('ac2','#00e5ff')};--ac3:{p.get('ac3','#8b5cf6')};--ok:{p.get('ok','#10f5a0')};--tx:#f4f7ff;--muted:rgba(244,247,255,.72)}}
*{{box-sizing:border-box;margin:0}}html{{background:var(--bg)}}
body{{background:var(--bg);color:var(--tx);font-family:-apple-system,BlinkMacSystemFont,Inter,system-ui,sans-serif;overflow-x:hidden}}
em{{font-style:normal;background:linear-gradient(90deg,var(--ac),var(--ac2),var(--ok));-webkit-background-clip:text;background-clip:text;color:transparent}}
#bg-canvas{{position:fixed;inset:0;width:100%;height:100%;z-index:0;pointer-events:none}}
.nav{{position:fixed;inset:0 0 auto;z-index:20;display:flex;justify-content:space-between;align-items:center;padding:calc(env(safe-area-inset-top) + 14px) 22px 14px;backdrop-filter:blur(14px);background:linear-gradient(180deg,rgba(3,5,12,.82),rgba(3,5,12,0))}}
.brand{{display:inline-flex;align-items:center;color:var(--tx);text-decoration:none;letter-spacing:.25em;font-size:13px}}
.nav-logo{{height:26px;width:auto;display:block;filter:drop-shadow(0 2px 10px rgba(0,229,255,.45))}}
.nav-tag{{font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--muted);display:none}}@media(min-width:720px){{.nav-tag{{display:inline-block}}}}
.nav-cta{{color:var(--tx);text-decoration:none;font-size:11px;letter-spacing:.18em;text-transform:uppercase;padding:8px 16px;border-radius:999px;border:1px solid rgba(0,229,255,.35);background:rgba(0,229,255,.08)}}
.progress{{position:fixed;top:0;left:0;height:3px;width:100%;transform-origin:0 0;transform:scaleX(0);background:linear-gradient(90deg,var(--ac),var(--ac2),var(--ok));z-index:30}}
.chapters{{position:fixed;right:14px;top:50%;transform:translateY(-50%);z-index:22;display:flex;flex-direction:column;gap:10px}}
.chap{{background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.15);color:rgba(244,247,255,.5);width:32px;height:32px;border-radius:50%;font-size:10px;font-weight:700;cursor:pointer;display:grid;place-items:center;transition:all .3s}}
.chap.is-active{{color:#020612;background:linear-gradient(135deg,var(--ac2),var(--ok));border-color:transparent;transform:scale(1.12)}}
.scene{{position:relative;z-index:2;min-height:100svh;display:flex;align-items:center;justify-content:center;text-align:center;padding:80px 20px}}
.devices,.feat,.diff,.founder{{padding:0;display:block}}.pin{{height:100svh;width:100%;position:relative;overflow:hidden;display:flex;align-items:center;justify-content:center}}
.glow{{position:absolute;border-radius:50%;filter:blur(100px);opacity:.35;pointer-events:none}}.g1{{width:56vmax;height:56vmax;background:var(--ac);top:-20%;left:-18%}}.g2{{width:46vmax;height:46vmax;background:var(--ac3);bottom:-22%;right:-14%}}.g3{{width:56vmax;height:56vmax;background:radial-gradient(circle,var(--ac2),var(--ac3));opacity:.2}}
.eyebrow{{letter-spacing:.3em;text-transform:uppercase;font-size:11px;color:var(--ac2);margin-bottom:16px}}
.hero-logo-wrap{{margin:0 auto 18px;display:inline-block;animation:logoFloat 5s ease-in-out infinite}}@keyframes logoFloat{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-8px)}}}}
.hero-logo{{width:min(260px,64vw);height:auto;display:block;filter:drop-shadow(0 2px 0 rgba(165,243,252,.7)) drop-shadow(0 14px 28px rgba(0,229,255,.5))}}
h1{{font-size:clamp(36px,8vw,104px);line-height:1.04;font-weight:800;letter-spacing:-.035em}}.ln{{display:block;overflow:hidden}}.ln i{{display:block;font-style:normal}}
.sub{{margin:22px auto 0;max-width:580px;color:var(--muted);font-size:clamp(15px,2vw,19px);line-height:1.55}}
.hint{{margin-top:36px;display:inline-flex;flex-direction:column;align-items:center;gap:8px;font-size:11px;letter-spacing:.25em;text-transform:uppercase;opacity:.65}}.hint-line{{width:1px;height:32px;background:linear-gradient(180deg,var(--ac2),transparent)}}
.dev-wrap{{position:relative;z-index:2;width:min(980px,92vw);display:flex;flex-direction:column;align-items:center;gap:24px}}.sec-t{{font-size:clamp(28px,5vw,52px);letter-spacing:-.025em}}
.real-device-stage{{position:relative;width:min(900px,92vw);border-radius:24px;overflow:hidden;border:1px solid rgba(0,229,255,.28)}}.real-device-img{{width:100%;height:auto;display:block}}
.real-device-placeholder{{padding:80px 24px;background:rgba(255,255,255,.04);font-weight:700}}
.hotspot{{position:absolute;display:flex;align-items:center;gap:10px;padding:8px 14px;border-radius:999px;background:rgba(3,5,12,.78);border:1px solid rgba(0,229,255,.45);backdrop-filter:blur(10px);text-align:left}}.hs-mac{{left:8%;top:18%}}.hs-ip{{right:8%;bottom:16%}}
.hs-dot{{width:10px;height:10px;border-radius:50%;background:var(--ac2)}}.hs-dot.ok{{background:var(--ok)}}.hs-tag b{{display:block;font-size:12px}}.hs-tag small{{display:block;font-size:10px;color:var(--ac2)}}
.telao-bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:0;opacity:.6}}.telao-vignette{{position:absolute;inset:0;z-index:0;background:linear-gradient(180deg,rgba(3,5,12,.85),rgba(3,5,12,.25) 45%,rgba(3,5,12,.92))}}
.feat-pin{{flex-direction:column;justify-content:center;align-items:stretch;gap:26px;padding:70px 0 30px}}.feat-head,.telao-viewport{{position:relative;z-index:2}}
.track-wrap{{position:relative;width:100%;overflow:hidden;padding:24px 0 30px}}.rail-line{{position:absolute;top:50px;left:4vw;right:4vw;height:2px;background:rgba(255,255,255,.1)}}.rail-fill{{height:100%;width:0%;background:linear-gradient(90deg,var(--ac),var(--ac2),var(--ok))}}
.cards{{position:relative;z-index:1;display:flex;gap:24px;padding:0 10vw;width:max-content}}.card{{width:min(340px,78vw);padding:26px 24px;text-align:left;border-radius:20px;background:rgba(9,14,28,.82);border:1px solid rgba(255,255,255,.1);backdrop-filter:blur(14px);transition:all .35s}}
.card.is-active{{border-color:rgba(0,229,255,.7);transform:translateY(-6px)}}.card-node{{width:12px;height:12px;border-radius:50%;background:rgba(255,255,255,.22);margin-bottom:14px}}.card.is-active .card-node{{background:var(--ok)}}
.card-media{{width:100%;aspect-ratio:16/9;border-radius:12px;overflow:hidden;margin-bottom:12px}}.card-media img{{width:100%;height:100%;object-fit:cover;display:block;transition:transform 6s ease}}.card.is-active .card-media img{{transform:scale(1.1)}}
.card .num{{display:block;color:var(--ac2);font-size:11px;font-weight:700;letter-spacing:.2em}}.card h3{{margin:10px 0 8px;font-size:24px}}.card p{{color:var(--muted);line-height:1.5;font-size:14px}}.card-link{{margin-top:16px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--ok)}}
.diff-wrap{{position:relative;z-index:2;max-width:900px;padding:0 22px}}.diff-title{{font-size:clamp(30px,6vw,64px);line-height:1.1;font-weight:800}}.d-line{{display:block}}
.flow-board{{margin-top:38px;display:flex;align-items:center;justify-content:center;flex-wrap:wrap}}.f-node{{width:200px;padding:20px 16px;border-radius:18px;background:rgba(9,14,28,.82);border:1px solid rgba(255,255,255,.14);transition:all .4s}}.f-node.is-lit{{border-color:var(--ok);transform:translateY(-5px)}}.f-node i{{display:block;font-style:normal;font-size:26px;margin-bottom:6px}}.f-node b{{display:block;font-size:15px}}.f-node span{{display:block;font-size:12px;color:var(--ac2)}}
.f-beam{{position:relative;width:64px;height:3px;background:linear-gradient(90deg,var(--ac),var(--ac2),var(--ok))}}
.founder-grid{{position:relative;z-index:2;width:min(1000px,92vw);display:grid;grid-template-columns:minmax(240px,360px) 1fr;gap:40px;align-items:center;text-align:left}}
.founder-3d{{position:relative;perspective:1000px}}.founder-ring{{position:absolute;inset:-12px;border-radius:32px;background:conic-gradient(var(--ac),var(--ac2),var(--ok),var(--ac));filter:blur(22px);opacity:.4}}
.founder-card{{position:relative;width:100%;aspect-ratio:3/4;border-radius:26px;overflow:hidden;background:#090e1d;border:1.5px solid rgba(0,229,255,.45)}}.founder-img{{width:100%;height:100%;object-fit:cover;object-position:50% 15%;display:block}}
.founder-badge{{position:absolute;left:14px;right:14px;bottom:14px;padding:12px 14px;border-radius:14px;background:rgba(3,5,12,.78);border:1px solid rgba(0,229,255,.4);backdrop-filter:blur(10px);display:flex;flex-direction:column}}.founder-badge b{{font-size:14px}}.founder-badge small{{font-size:10px;color:var(--ac2);text-transform:uppercase;letter-spacing:.14em}}
.founder-desc{{margin-top:16px;color:var(--muted);line-height:1.6}}
.cta{{flex-direction:column;gap:20px;overflow:hidden}}.rings{{position:absolute;inset:0;display:grid;place-items:center;pointer-events:none}}.ring{{position:absolute;border-radius:50%;border:1px solid rgba(0,229,255,.2)}}.r1{{width:34vmin;height:34vmin}}.r2{{width:62vmin;height:62vmin}}.r3{{width:90vmin;height:90vmin}}
.btn{{position:relative;padding:18px 38px;border-radius:999px;background:linear-gradient(90deg,var(--ac),var(--ac2),var(--ok));color:#020612;font-weight:800;text-decoration:none}}
.fab{{position:fixed;right:18px;bottom:18px;z-index:25;width:54px;height:54px;border-radius:50%;display:grid;place-items:center;font-size:22px;text-decoration:none;background:linear-gradient(135deg,var(--ac),var(--ac2))}}
@media(max-width:760px){{.founder-grid{{grid-template-columns:1fr;text-align:center}}.f-beam{{width:3px;height:28px}}}}
"""

    app_js = f"""(function () {{
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const P = {json.dumps(preset)};
  const CHAPS = {json.dumps(chap_ids)};

  // Transparent logo extraction for white-on-black logos
  document.querySelectorAll('.logo-clean').forEach((imgEl) => {{
    const s = new Image();
    s.crossOrigin = 'anonymous';
    s.onload = function () {{
      const c = document.createElement('canvas');
      c.width = s.naturalWidth; c.height = s.naturalHeight;
      const ctx = c.getContext('2d'); ctx.drawImage(s, 0, 0);
      const id = ctx.getImageData(0, 0, c.width, c.height); const d = id.data;
      let minX = c.width, minY = c.height, maxX = 0, maxY = 0;
      for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {{
        const i = (y * c.width + x) * 4;
        const lum = 0.299 * d[i] + 0.587 * d[i+1] + 0.114 * d[i+2];
        if (lum < 32) {{ d[i+3] = 0; }} else {{
          d[i] = 255; d[i+1] = 255; d[i+2] = 255;
          d[i+3] = Math.min(255, Math.round(((lum - 32) / 223) * 255));
          if (x < minX) minX = x; if (x > maxX) maxX = x;
          if (y < minY) minY = y; if (y > maxY) maxY = y;
        }}
      }}
      ctx.putImageData(id, 0, 0);
      const cw = Math.max(1, maxX - minX + 12), ch = Math.max(1, maxY - minY + 12);
      const out = document.createElement('canvas'); out.width = cw; out.height = ch;
      out.getContext('2d').drawImage(c, Math.max(0, minX - 6), Math.max(0, minY - 6), cw, ch, 0, 0, cw, ch);
      imgEl.src = out.toDataURL('image/png');
    }};
    s.src = imgEl.getAttribute('src');
  }});

  if (!window.gsap || !window.ScrollTrigger) return;
  gsap.registerPlugin(ScrollTrigger);

  let lenis = null;
  if (window.Lenis && !reduced) {{
    lenis = new Lenis({{ lerp: P.lerp, wheelMultiplier: P.wheel, touchMultiplier: P.touch, syncTouch: true, smoothWheel: true }});
    lenis.on('scroll', ScrollTrigger.update);
    gsap.ticker.add((t) => lenis.raf(t * 1000));
    gsap.ticker.lagSmoothing(0);
  }}

  const chapBtns = document.querySelectorAll('.chap');
  chapBtns.forEach((btn) => btn.addEventListener('click', () => {{
    const t = document.querySelector(btn.dataset.target);
    if (!t) return;
    if (lenis) lenis.scrollTo(t, {{ duration: 1.4 }}); else t.scrollIntoView({{ behavior: 'smooth' }});
  }}));

  ScrollTrigger.create({{ start: 0, end: 'max', onUpdate: (s) => gsap.set('.progress', {{ scaleX: s.progress }}) }});
  CHAPS.forEach((sel, idx) => {{
    if (!document.querySelector(sel)) return;
    ScrollTrigger.create({{
      trigger: sel, start: 'top 55%', end: 'bottom 55%',
      onToggle: (self) => {{ if (self.isActive) chapBtns.forEach((b, i) => b.classList.toggle('is-active', i === idx)); }}
    }});
  }});

  if (!reduced) {{
    // 01 · Hero zoom-through continuous exit
    if (document.querySelector('#hero')) {{
      gsap.from('.hero-in > *', {{ opacity: 0, y: 28, duration: 0.9, stagger: 0.12, ease: 'power3.out' }});
      gsap.to('.hero-in', {{
        scrollTrigger: {{ trigger: '#hero', start: 'top top', end: 'bottom top', scrub: P.scrub }},
        y: -90, scale: 1.08, opacity: 0
      }});
    }}
    // 02 · Devices multidirectional entrance (depth + left/right hotspots)
    if (document.querySelector('#devices')) {{
      gsap.timeline({{ scrollTrigger: {{ trigger: '#devices', start: 'top top', end: '+=' + P.pin_dev + '%', scrub: P.scrub, pin: '.dev-pin' }} }})
        .fromTo('.dev-head', {{ opacity: 0, y: -40 }}, {{ opacity: 1, y: 0 }}, 0.04)
        .fromTo('#real-device-stage', {{ opacity: 0, scale: 0.86, rotateX: 8 }}, {{ opacity: 1, scale: 1, rotateX: 0 }}, 0.12)
        .fromTo('.hs-mac', {{ opacity: 0, x: -60 }}, {{ opacity: 1, x: 0 }}, 0.34)
        .fromTo('.hs-ip', {{ opacity: 0, x: 60 }}, {{ opacity: 1, x: 0 }}, 0.48)
        .to('.dev-wrap', {{ opacity: 0.15, scale: 0.95 }}, 0.9);
    }}
    // 03 · 3D Horizontal connected cards
    const track = document.getElementById('cards-track');
    const cards = gsap.utils.toArray('.card');
    const railFill = document.getElementById('rail-fill');
    if (track && cards.length) {{
      const dist = () => Math.max(0, track.scrollWidth - window.innerWidth + window.innerWidth * 0.14);
      gsap.to(track, {{
        x: () => -dist(), ease: 'none',
        scrollTrigger: {{
          trigger: '#feat', start: 'top top', end: () => '+=' + Math.max(1400, dist() * P.pin_mult),
          scrub: P.scrub, pin: '.feat-pin', invalidateOnRefresh: true,
          onUpdate: (s) => {{
            if (railFill) railFill.style.width = (s.progress * 100).toFixed(1) + '%';
            const a = Math.min(cards.length - 1, Math.floor(s.progress * cards.length));
            cards.forEach((c, i) => c.classList.toggle('is-active', i <= a));
          }}
        }}
      }});
    }}
    // 04 · Diagonal staggered workflow
    const fNodes = gsap.utils.toArray('.f-node');
    if (fNodes.length) {{
      gsap.timeline({{
        scrollTrigger: {{
          trigger: '#diff', start: 'top top', end: '+=' + P.pin_diff + '%', scrub: P.scrub, pin: '.diff-pin',
          onUpdate: (s) => {{
            const lit = Math.min(fNodes.length - 1, Math.floor(s.progress * fNodes.length));
            fNodes.forEach((n, i) => n.classList.toggle('is-lit', i <= lit));
          }}
        }}
      }})
        .fromTo('.diff-title', {{ opacity: 0, y: 40 }}, {{ opacity: 1, y: 0 }}, 0.08)
        .fromTo('.f-node', {{ opacity: 0, y: 40, scale: 0.9 }}, {{ opacity: 1, y: 0, scale: 1, stagger: 0.14 }}, 0.25);
    }}
    // 05 · Founder 3D opposite-side slide
    if (document.querySelector('#founder')) {{
      gsap.timeline({{ scrollTrigger: {{ trigger: '#founder', start: 'top top', end: '+=150%', scrub: P.scrub, pin: '.founder-pin' }} }})
        .fromTo('.founder-3d', {{ opacity: 0, x: -70, rotateY: -14 }}, {{ opacity: 1, x: 0, rotateY: 0 }}, 0.1)
        .fromTo('.founder-copy > *', {{ opacity: 0, x: 60 }}, {{ opacity: 1, x: 0, stagger: 0.12 }}, 0.24);
    }}
  }}
}})();
"""

    (out / "index.html").write_text(index_html, encoding="utf-8")
    (out / "style.css").write_text(style_css, encoding="utf-8")
    (out / "app.js").write_text(app_js, encoding="utf-8")
    (out / "briefing.json").write_text(json.dumps(asdict(briefing), ensure_ascii=False, indent=2), encoding="utf-8")

    audit = auditar_site(out)
    return {
        "ok": audit["ok"],
        "slug": briefing.slug,
        "output_dir": str(out),
        "modulos": mods,
        "ritmo_scroll": briefing.ritmo_scroll,
        "audit": audit,
    }


def auditar_site(output_dir: str | Path) -> dict[str, Any]:
    """QA Visual técnico: valida arquivos obrigatórios e sintaxe JS."""
    out = Path(output_dir)
    errors: list[str] = []
    for fname in ("index.html", "style.css", "app.js", "briefing.json"):
        fpath = out / fname
        if not fpath.is_file() or fpath.stat().st_size == 0:
            errors.append(f"Arquivo ausente ou vazio: {fname}")

    js_path = out / "app.js"
    if js_path.is_file():
        res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
        if res.returncode != 0:
            errors.append(f"Erro de sintaxe JS: {res.stderr.strip()}")

    return {"ok": len(errors) == 0, "errors": errors}
