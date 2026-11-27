import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from site_builder.engine import SiteBriefing, build_site, auditar_site


def test_build_connect_site(tmp_path):
    src = Path("/home/ubuntu/workspaces/Projetos/connect-site-piloto")
    briefing = SiteBriefing(
        slug="connect-teste",
        marca="Connect",
        subtitulo_marca="Soluções Tecnológicas",
        ritmo_scroll="equilibrado",
        logo_path=str(src / "logo-connect.jpg"),
        devices_image=str(src / "devices-real.jpg"),
        telao_image=str(src / "telao-rua.jpg"),
        founder_photo=str(src / "eduardo-criador.jpg"),
    )
    res = build_site(briefing, tmp_path / "out")
    assert res["ok"] is True
    assert res["audit"]["ok"] is True
    assert (tmp_path / "out" / "index.html").is_file()
    assert (tmp_path / "out" / "style.css").is_file()
    assert (tmp_path / "out" / "app.js").is_file()
    assert auditar_site(tmp_path / "out")["ok"] is True
