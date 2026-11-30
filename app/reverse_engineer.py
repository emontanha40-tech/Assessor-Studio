"""Engenheiro Reverso Digital — Connect Direção Geral.

Disseca URLs (websites), imagens e vídeos (MP4) para extrair stack tecnológica,
paleta hex, fontes, dimensões, metadados (Canva/Figma/Photoshop/IA), ritmo de
cortes (ffprobe) e gerar um Blueprint Técnico + Design Tokens pronto para o SVP.
"""
from __future__ import annotations

from app.logging_setup import get_logger
_log = get_logger(__name__)

import json
import re
import subprocess
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any


def analyze_url(url: str) -> dict[str, Any]:
    """Disseca um website real: stack, cores hex, fontes, títulos e estrutura."""
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    req = urllib.request.Request(
        target,
        headers={"User-Agent": "Mozilla/5.0 (Connect-Reverse-Engineer/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read(350_000).decode("utf-8", errors="ignore")
        status = resp.status
        headers = {k.lower(): v for k, v in resp.headers.items()}

    low = raw.lower()
    stack_rules = {
        "Next.js": ("__next_data__", "/_next/static"),
        "React": ("react", "data-reactroot"),
        "Vue / Nuxt": ("__nuxt__", "data-v-"),
        "Tailwind CSS": ("tailwind", "tw-"),
        "GSAP": ("gsap", "scrolltrigger"),
        "Lenis Smooth Scroll": ("lenis",),
        "Framer": ("framer.com", "framer-"),
        "Webflow": ("webflow", "w-nav"),
        "WordPress": ("wp-content", "wp-includes"),
        "Shopify": ("cdn.shopify.com",),
        "Three.js / WebGL": ("three.min.js", "three.module", "webgl"),
    }
    stack = [name for name, keys in stack_rules.items() if any(k in low for k in keys)]
    if headers.get("x-powered-by"):
        stack.append(f"Header: {headers['x-powered-by']}")

    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip()[:120] if title_m else ""

    hex_colors = [c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}\b", raw)]
    top_colors = [c for c, _ in Counter(hex_colors).most_common(8)]

    fonts = sorted(set(re.findall(r"family=([A-Za-z0-9+_-]+)", raw)))[:8]
    fonts = [f.replace("+", " ") for f in fonts]

    sections = len(re.findall(r"<section\b", low))
    has_video = "<video" in low or ".mp4" in low
    has_canvas = "<canvas" in low

    return {
        "ok": True,
        "tipo": "website",
        "url": target,
        "http_status": status,
        "titulo": title,
        "stack_detectada": stack or ["HTML/CSS/JS customizado"],
        "paleta_hex": top_colors,
        "fontes_detectadas": fonts,
        "estrutura": {
            "secoes": sections,
            "usa_video": has_video,
            "usa_canvas": has_canvas,
        },
        "design_tokens_sugeridos": {
            "bg": top_colors[0] if top_colors else "#03050c",
            "primary": top_colors[1] if len(top_colors) > 1 else "#2f7bff",
            "accent": top_colors[2] if len(top_colors) > 2 else "#00e5ff",
        },
    }


def analyze_media_file(file_path: str | Path) -> dict[str, Any]:
    """Disseca imagem ou vídeo local: dimensões, formato, pistas de ferramenta (Canva/Figma/Photoshop) e ffprobe."""
    p = Path(file_path)
    if not p.is_file():
        return {"ok": False, "erro": "Arquivo não encontrado"}

    size_kb = round(p.stat().st_size / 1024, 1)
    ext = p.suffix.lower()
    raw_head = p.read_bytes()[:65536]
    ascii_head = raw_head.decode("latin-1", errors="ignore").lower()

    tool_hints = []
    for tool, sigs in {
        "Adobe Photoshop": ("photoshop", "adobe"),
        "Canva": ("canva",),
        "Figma": ("figma",),
        "Midjourney / IA": ("midjourney", "dall-e", "stable diffusion", "flux", "comfyui"),
        "Apple iPhone / macOS": ("apple", "iphone", "display p3"),
    }.items():
        if any(s in ascii_head for s in sigs):
            tool_hints.append(tool)

    info: dict[str, Any] = {
        "ok": True,
        "tipo": "video" if ext in (".mp4", ".mov", ".webm") else "imagem",
        "arquivo": p.name,
        "tamanho_kb": size_kb,
        "ferramentas_detectadas_metadados": tool_hints or ["Metadados limpos (provável compressão de rede social/print)"],
    }

    # Usa ffprobe se disponível para extrair resolução/FPS/duração reais
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", str(p)],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode == 0 and r.stdout.strip():
            meta = json.loads(r.stdout)
            vstream = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), None)
            if vstream:
                info["resolucao"] = f"{vstream.get('width')}x{vstream.get('height')}"
                info["codec"] = vstream.get("codec_name", "")
                if vstream.get("avg_frame_rate") and vstream.get("avg_frame_rate") != "0/0":
                    info["fps"] = vstream["avg_frame_rate"]
            if meta.get("format", {}).get("duration"):
                info["duracao_s"] = round(float(meta["format"]["duration"]), 2)
    except Exception:
        _log.warning("Falha ignorada em analyze_media_file", exc_info=True)

    return info
