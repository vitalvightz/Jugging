"""Self-contained HTML/CSS templates for UNLXCK Instagram posts & Reel covers.

Preserves the exact approved visual direction:
- Corner Telemetry core (Obsidian #050506 / #090A0C, Carbon #14161A, Crimson #E0354F, Amber #E5A93C)
- Bundled Industrial DIN display typography + JetBrains Mono + Inter (zero external CDNs)
- Segmented DIN tick-meters & GPP -> SPP -> TAPER curves
- Native UNLXCK / IQ 5-segment progress & Corner Debate layouts
- Matte White UNLXCK Graffiti + physically accurate 3D slender titanium iPhone for UI slides
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

CONTENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = CONTENT_DIR.parent
FONTS_DIR = CONTENT_DIR / "assets" / "fonts"
MEDIA_DIR = CONTENT_DIR / "assets" / "media"
BRAND_DIR = REPO_ROOT / "web" / "public" / "brand"


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def resolve_asset_file(rel_path: str, uploads_dir: Path | None = None) -> Path:
    """Resolve an image relative reference safely across uploads, content/assets, and web/public/brand."""
    clean = str(rel_path or "").strip().lstrip("/")
    if not clean:
        clean = "ringside.webp"

    if clean.startswith("library/"):
        clean = clean[len("library/"):]

    roots: list[Path] = []
    if uploads_dir is not None:
        up = Path(uploads_dir).resolve()
        roots.append(up)
        media_lib = (up.parent / "media").resolve()
        if media_lib != up:
            roots.append(media_lib)
    roots.extend([
        (CONTENT_DIR / "assets").resolve(),
        MEDIA_DIR.resolve(),
        BRAND_DIR.resolve(),
    ])

    for root in roots:
        if not root.exists():
            continue
        candidate = (root / clean).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return candidate
        # Also allow bare filename lookup inside uploads / media / brand
        bare = (root / Path(clean).name).resolve()
        if bare.is_relative_to(root) and bare.is_file():
            return bare

    fallback = (BRAND_DIR / "ringside.webp").resolve()
    if fallback.is_file():
        return fallback
    return (MEDIA_DIR / "white_graffiti.webp").resolve()


def _file_uri(path: Path) -> str:
    return path.resolve().as_uri()


def _img_framing_style(slide: dict[str, Any], default_x: float = 50.0, default_y: float = 50.0) -> str:
    """Return safe CSS object-position + zoom transform from optional slide framing fields."""
    try:
        px = float(slide["imgPosX"]) if slide.get("imgPosX") not in (None, "") else default_x
    except (TypeError, ValueError):
        px = default_x
    try:
        py = float(slide["imgPosY"]) if slide.get("imgPosY") not in (None, "") else default_y
    except (TypeError, ValueError):
        py = default_y
    try:
        zoom = float(slide["imgZoom"]) if slide.get("imgZoom") not in (None, "") else 1.0
    except (TypeError, ValueError):
        zoom = 1.0
    px = max(0.0, min(100.0, px))
    py = max(0.0, min(100.0, py))
    zoom = max(1.0, min(2.5, zoom))
    css = f"object-position:{px:.1f}% {py:.1f}%;"
    if zoom > 1.001:
        css += f"transform:scale({zoom:.2f});transform-origin:{px:.1f}% {py:.1f}%;"
    return css


def _base_css() -> str:
    din700 = _file_uri(FONTS_DIR / "din-display-700.woff2")
    din800 = _file_uri(FONTS_DIR / "din-display-800.woff2")
    mono600 = _file_uri(FONTS_DIR / "tech-mono-600.woff2")
    sans500 = _file_uri(FONTS_DIR / "body-sans-500.woff2")

    return f"""
    @font-face {{
      font-family: 'UNLXCK DIN';
      src: url('{din700}') format('woff2');
      font-weight: 700;
      font-style: normal;
    }}
    @font-face {{
      font-family: 'UNLXCK DIN';
      src: url('{din800}') format('woff2');
      font-weight: 800;
      font-style: normal;
    }}
    @font-face {{
      font-family: 'UNLXCK Mono';
      src: url('{mono600}') format('woff2');
      font-weight: 600;
      font-style: normal;
    }}
    @font-face {{
      font-family: 'UNLXCK Sans';
      src: url('{sans500}') format('woff2');
      font-weight: 500;
      font-style: normal;
    }}

    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      margin: 0;
      padding: 0;
      overflow: hidden;
      background: #050506;
      color: #F5F6F8;
      font-family: 'UNLXCK Sans', -apple-system, BlinkMacSystemFont, sans-serif;
      -webkit-font-smoothing: antialiased;
    }}

    .din-head {{
      font-family: 'UNLXCK DIN', 'Arial Narrow', sans-serif;
      font-weight: 800;
      letter-spacing: 0.025em;
      line-height: 0.98;
      text-transform: uppercase;
    }}
    .mono {{
      font-family: 'UNLXCK Mono', monospace;
      font-weight: 600;
    }}
    .bg-grid-hud {{
      background-color: #090A0C;
      background-image:
        linear-gradient(to right, rgba(255,255,255,0.038) 2px, transparent 2px),
        linear-gradient(to bottom, rgba(255,255,255,0.038) 2px, transparent 2px);
      background-size: 56px 56px;
    }}
    .oled-screen {{
      filter: contrast(1.06) brightness(1.10) saturate(1.06);
    }}
    .phone-3d-stage {{
      perspective: 2600px;
      perspective-origin: 50% 42%;
    }}
    .phone-3d-assembly {{
      transform: rotateY(14deg) rotateX(6deg) rotateZ(-1.2deg);
      transform-style: preserve-3d;
      position: relative;
    }}
    .phone-3d-chassis {{
      border-radius: 76px;
      padding: 15px;
      background: linear-gradient(115deg, #6A7282 0%, #2D313B 22%, #17191F 68%, #484E5C 100%);
      box-shadow:
        3px 1.5px 0 #3E4350,
        6px 3px 0 #323642,
        9px 4.5px 0 #262A34,
        12px 6px 0 #1C1F27,
        15px 7.5px 0 #13151B,
        18px 9px 0 #0B0C10,
        64px 82px 130px rgba(0,0,0,0.92),
        -16px 26px 75px rgba(0,0,0,0.65),
        0 0 130px rgba(224,53,79,0.20);
    }}
    .phone-3d-chassis-light {{
      box-shadow:
        3px 1.5px 0 #3E4350,
        6px 3px 0 #2E323D,
        9px 4.5px 0 #20232B,
        12px 6px 0 #15171D,
        15px 7.5px 0 #0C0D11,
        58px 72px 115px rgba(10,12,18,0.38),
        16px 32px 54px rgba(10,12,18,0.22);
    }}
    .phone-3d-inner-glass {{
      border-radius: 61px;
      background: #060709;
      overflow: hidden;
      box-shadow: 0 0 0 2px rgba(255,255,255,0.09) inset;
      width: 100%;
      height: 100%;
      display: flex;
      flex-direction: column;
      position: relative;
    }}
    .glass-sheen {{
      background: linear-gradient(128deg, rgba(255,255,255,0.15) 0%, rgba(255,255,255,0.03) 26%, transparent 48%);
    }}
    """


def _render_inner_4x5(slide: dict[str, Any], uploads_dir: Path | None = None) -> tuple[str, bool]:
    """Return (inner_1080x1350_html, is_light_backdrop)."""
    kind = str(slide.get("kind") or "hud-photo-minimal")
    logo_uri = _file_uri(resolve_asset_file("unlxck-logo.png", uploads_dir))

    # 1. T1: HUD Action Photography Frame
    if kind == "hud-photo-minimal":
        raw_img = str(slide.get("img") or "").strip()
        use_obsidian = (not raw_img) or raw_img.lower() == "obsidian"
        if use_obsidian:
            bg_layer = """
              <div style="position:absolute;inset:0;background:#07080A;background-image:radial-gradient(ellipse 85% 55% at 50% 28%, rgba(224,53,79,0.22), transparent 68%), radial-gradient(circle at 80% 85%, rgba(255,255,255,0.06), transparent 55%);"></div>
              <div class="bg-grid-hud" style="position:absolute;inset:0;opacity:0.45;"></div>
            """
        else:
            img_uri = _file_uri(resolve_asset_file(raw_img, uploads_dir))
            framing = _img_framing_style(slide, default_x=50.0, default_y=25.0)
            bg_layer = f'<img src="{img_uri}" alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;{framing}" />'
        kicker = _esc(slide.get("kicker") or "UNLXCK")
        headline = _esc(slide.get("headline") or "")
        metric_left = _esc(slide.get("metricLeft") or "UNLXCK")
        metric_right = _esc(slide.get("metricRight") or "")
        reticle = ""
        if slide.get("vectorOverlay") == "angle":
            reticle = """
            <svg style="position:absolute;inset:0;width:1080px;height:1350px;pointer-events:none;opacity:0.68;" viewBox="0 0 360 450" fill="none">
              <circle cx="136" cy="205" r="24" stroke="#E0354F" stroke-width="1.2" stroke-dasharray="3 3" />
              <line x1="160" y1="205" x2="235" y2="178" stroke="#F5F6F8" stroke-width="1.2" stroke-dasharray="4 3" />
              <circle cx="235" cy="178" r="3.5" fill="#E0354F" />
            </svg>
            """
        return (
            f"""
            <div style="position:relative;width:1080px;height:1350px;background:#090A0C;overflow:hidden;">
              {bg_layer}
              <div style="position:absolute;inset:0;background:linear-gradient(to top, rgba(9,10,12,0.96) 0%, rgba(9,10,12,0.18) 52%, rgba(9,10,12,0.48) 100%);"></div>
              <div style="position:absolute;top:28px;left:28px;width:30px;height:30px;border-top:3px solid rgba(224,53,79,0.92);border-left:3px solid rgba(224,53,79,0.92);"></div>
              <div style="position:absolute;top:28px;right:28px;width:30px;height:30px;border-top:3px solid rgba(255,255,255,0.32);border-right:3px solid rgba(255,255,255,0.32);"></div>
              <div style="position:absolute;bottom:28px;left:28px;width:30px;height:30px;border-bottom:3px solid rgba(255,255,255,0.32);border-left:3px solid rgba(255,255,255,0.32);"></div>
              <div style="position:absolute;bottom:28px;right:28px;width:30px;height:30px;border-bottom:3px solid rgba(224,53,79,0.92);border-right:3px solid rgba(224,53,79,0.92);"></div>
              {reticle}
              <div style="position:relative;z-index:10;height:100%;padding:64px;display:flex;flex-direction:column;justify-content:space-between;">
                <div style="display:flex;align-items:center;justify-content:space-between;">
                  <span class="mono" style="font-size:28px;letter-spacing:0.14em;text-transform:uppercase;color:#F5F6F8;background:rgba(9,10,12,0.78);border:2px solid rgba(255,255,255,0.16);padding:10px 20px;">{kicker}</span>
                  <img src="{logo_uri}" alt="" style="width:54px;height:54px;border-radius:8px;opacity:0.92;" />
                </div>
                <div>
                  <h1 class="din-head" style="font-size:78px;color:#F5F6F8;text-shadow:0 6px 28px rgba(0,0,0,0.75);margin-bottom:24px;">{headline}</h1>
                  <div class="mono" style="border-top:2px solid rgba(255,255,255,0.18);padding-top:20px;display:flex;align-items:center;justify-content:space-between;font-size:28px;letter-spacing:0.12em;text-transform:uppercase;">
                    <span style="color:#8A909E;">{metric_left}</span>
                    <span style="color:#E0354F;font-weight:700;">{metric_right}</span>
                  </div>
                </div>
              </div>
            </div>
            """,
            False,
        )

    # 2. T2A: Native Fight IQ Dark-Lab Card
    if kind == "fight-iq-lab":
        code = _esc(slide.get("code") or "FIGHT IQ / 01")
        step = int(slide.get("step") or 2)
        question = _esc(slide.get("question") or slide.get("headline") or "")
        sub = _esc(slide.get("sub") or "")
        cta = _esc(slide.get("cta") or "REEL · PAUSE & CALL IT")
        options = slide.get("options") or []

        segs = []
        for n in range(1, 6):
            bg = "#E5A93C" if n == step else ("#E0354F" if n < step else "rgba(255,255,255,0.15)")
            segs.append(f'<div style="height:10px;border-radius:999px;background:{bg};"></div>')

        opt_rows = []
        for opt in options:
            active = bool(opt.get("active"))
            border = "rgba(224,53,79,0.75)" if active else "rgba(255,255,255,0.14)"
            bg = "rgba(224,53,79,0.12)" if active else "#14161A"
            key = _esc(opt.get("key") or "•")
            txt = _esc(opt.get("text") or "")
            opt_rows.append(
                f"""
                <div style="display:flex;align-items:center;gap:24px;border-radius:18px;border:2px solid {border};background:{bg};padding:28px 32px;">
                  <span class="mono" style="width:54px;height:54px;border-radius:12px;background:rgba(255,255,255,0.10);color:#F5F6F8;display:flex;align-items:center;justify-content:center;font-size:28px;flex-shrink:0;">{key}</span>
                  <span style="font-size:34px;color:#F5F6F8;line-height:1.22;">{txt}</span>
                </div>
                """
            )

        return (
            f"""
            <div class="bg-grid-hud" style="position:relative;width:1080px;height:1350px;padding:68px;display:flex;flex-direction:column;justify-content:space-between;">
              <div>
                <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:26px;">
                  <span class="mono" style="font-size:30px;letter-spacing:0.16em;text-transform:uppercase;color:#F5F6F8;">UNLXCK / <span style="color:#E0354F;">IQ</span></span>
                  <span class="mono" style="font-size:28px;letter-spacing:0.12em;color:#8A909E;">{code}</span>
                </div>
                <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:14px;">{''.join(segs)}</div>
              </div>

              <div style="display:flex;flex-direction:column;gap:22px;margin:auto 0;">
                <h1 class="din-head" style="font-size:70px;color:#F5F6F8;">{question}</h1>
                <p style="font-size:34px;color:#8A909E;margin-bottom:14px;">{sub}</p>
                <div style="display:flex;flex-direction:column;gap:20px;">{''.join(opt_rows)}</div>
              </div>

              <div class="mono" style="border-top:2px solid rgba(255,255,255,0.12);padding-top:24px;display:flex;align-items:center;justify-content:space-between;font-size:28px;letter-spacing:0.12em;text-transform:uppercase;">
                <span style="color:#E0354F;font-weight:700;">{cta}</span>
                <img src="{logo_uri}" alt="" style="width:46px;height:46px;border-radius:8px;" />
              </div>
            </div>
            """,
            False,
        )

    # 3. T2B: Corner Debate A/B Poll Card
    if kind == "ab-poll-lab":
        kicker = _esc(slide.get("kicker") or "CORNER DEBATE")
        headline = _esc(slide.get("headline") or "")
        label_a = _esc(slide.get("labelA") or "OPTION A")
        label_b = _esc(slide.get("labelB") or "OPTION B")
        opt_a = _esc(slide.get("optionA") or "")
        opt_b = _esc(slide.get("optionB") or "")
        footer = _esc(slide.get("footer") or "DROP A OR B IN THE COMMENTS")
        return (
            f"""
            <div class="bg-grid-hud" style="position:relative;width:1080px;height:1350px;padding:68px;display:flex;flex-direction:column;justify-content:space-between;">
              <div style="display:flex;align-items:center;justify-content:space-between;">
                <span class="mono" style="font-size:28px;letter-spacing:0.15em;text-transform:uppercase;color:#E0354F;">{kicker}</span>
                <img src="{logo_uri}" alt="" style="width:52px;height:52px;border-radius:8px;" />
              </div>

              <div style="display:flex;flex-direction:column;gap:38px;margin:auto 0;">
                <h1 class="din-head" style="font-size:74px;color:#F5F6F8;">{headline}</h1>
                <div style="display:flex;flex-direction:column;gap:26px;">
                  <div style="background:#14161A;border-left:8px solid #E0354F;padding:38px 40px;border-radius:0 18px 18px 0;">
                    <div class="mono" style="font-size:26px;color:#E0354F;letter-spacing:0.14em;margin-bottom:10px;">{label_a}</div>
                    <div class="din-head" style="font-size:50px;color:#F5F6F8;">{opt_a}</div>
                  </div>
                  <div style="background:#14161A;border-left:8px solid rgba(255,255,255,0.32);padding:38px 40px;border-radius:0 18px 18px 0;">
                    <div class="mono" style="font-size:26px;color:#8A909E;letter-spacing:0.14em;margin-bottom:10px;">{label_b}</div>
                    <div class="din-head" style="font-size:50px;color:#F5F6F8;">{opt_b}</div>
                  </div>
                </div>
              </div>

              <div class="mono" style="border-top:2px solid rgba(255,255,255,0.12);padding-top:24px;font-size:28px;letter-spacing:0.14em;text-transform:uppercase;color:#8A909E;">
                {footer}
              </div>
            </div>
            """,
            False,
        )

    # 4. T3A: Segmented DIN Telemetry Diagram Slide
    if kind == "tactical-diagram":
        kicker = _esc(slide.get("kicker") or "UNLXCK LAB")
        headline = _esc(slide.get("headline") or "")
        sub = _esc(slide.get("sub") or "")
        bars = slide.get("bars") or []

        bar_html = []
        tick_mask = "repeating-linear-gradient(to right, transparent, transparent 26px, rgba(9,10,12,0.88) 26px, rgba(9,10,12,0.88) 31px)"
        for b in bars:
            lbl = _esc(b.get("label") or "")
            pct = max(0, min(100, int(b.get("pct") or 0)))
            val_lbl = _esc(b.get("valueLabel")) if b.get("valueLabel") is not None else f"{pct}%"
            col = _esc(b.get("color") or "#E0354F")
            bar_html.append(
                f"""
                <div style="display:flex;flex-direction:column;gap:14px;">
                  <div class="mono" style="display:flex;justify-content:space-between;font-size:27px;letter-spacing:0.08em;">
                    <span style="color:#C7CCD6;">{lbl}</span>
                    <span style="color:{col};">{val_lbl}</span>
                  </div>
                  <div style="width:100%;height:22px;background:rgba(255,255,255,0.07);background-image:{tick_mask};overflow:hidden;">
                    <div style="width:{pct}%;height:100%;background:{col};background-image:{tick_mask};"></div>
                  </div>
                </div>
                """
            )

        return (
            f"""
            <div class="bg-grid-hud" style="position:relative;width:1080px;height:1350px;padding:68px;display:flex;flex-direction:column;justify-content:space-between;">
              <div style="display:flex;align-items:center;justify-content:space-between;">
                <span class="mono" style="font-size:28px;letter-spacing:0.15em;text-transform:uppercase;color:#E0354F;">{kicker}</span>
                <img src="{logo_uri}" alt="" style="width:52px;height:52px;border-radius:8px;" />
              </div>

              <div style="display:flex;flex-direction:column;gap:38px;margin:auto 0;">
                <div style="display:flex;flex-direction:column;gap:16px;">
                  <h1 class="din-head" style="font-size:74px;color:#F5F6F8;">{headline}</h1>
                  <p style="font-size:35px;color:#9BA1AE;line-height:1.35;">{sub}</p>
                </div>
                <div style="background:#14161A;border:2px solid rgba(255,255,255,0.10);border-radius:24px;padding:44px;display:flex;flex-direction:column;gap:34px;">
                  {''.join(bar_html)}
                </div>
              </div>

              <div class="mono" style="border-top:2px solid rgba(255,255,255,0.12);padding-top:22px;display:flex;justify-content:space-between;font-size:26px;letter-spacing:0.15em;color:#8A909E;">
                <span>UNLXCK LAB</span>
                <span style="color:#F5F6F8;">TELEMETRY</span>
              </div>
            </div>
            """,
            False,
        )

    # 5. T3B: Camp Architecture Phase Curve (GPP -> SPP -> TAPER)
    if kind == "phase-curve":
        kicker = _esc(slide.get("kicker") or "CAMP ARCHITECTURE")
        headline = _esc(slide.get("headline") or "GPP → SPP → TAPER")
        sub = _esc(slide.get("sub") or "")
        return (
            f"""
            <div class="bg-grid-hud" style="position:relative;width:1080px;height:1350px;padding:68px;display:flex;flex-direction:column;justify-content:space-between;">
              <div style="display:flex;align-items:center;justify-content:space-between;">
                <span class="mono" style="font-size:28px;letter-spacing:0.15em;text-transform:uppercase;color:#E0354F;">{kicker}</span>
                <img src="{logo_uri}" alt="" style="width:52px;height:52px;border-radius:8px;" />
              </div>

              <div style="display:flex;flex-direction:column;gap:32px;margin:auto 0;">
                <h1 class="din-head" style="font-size:76px;color:#F5F6F8;">{headline}</h1>
                <p style="font-size:35px;color:#9BA1AE;line-height:1.35;">{sub}</p>
                <div style="background:#14161A;border:2px solid rgba(255,255,255,0.10);border-radius:24px;padding:42px;">
                  <svg viewBox="0 0 300 135" style="width:100%;height:auto;overflow:visible;">
                    <line x1="10" y1="105" x2="290" y2="105" stroke="rgba(255,255,255,0.18)" stroke-width="1"/>
                    <line x1="105" y1="15" x2="105" y2="105" stroke="rgba(255,255,255,0.12)" stroke-dasharray="3 3"/>
                    <line x1="205" y1="15" x2="205" y2="105" stroke="rgba(255,255,255,0.12)" stroke-dasharray="3 3"/>
                    <path d="M 15 45 Q 65 20, 115 42 T 215 68 T 285 95" fill="none" stroke="#F5F6F8" stroke-width="3"/>
                    <path d="M 15 88 Q 75 78, 130 50 T 225 26 T 285 20" fill="none" stroke="#E0354F" stroke-width="3"/>
                    <circle cx="285" cy="20" r="4.5" fill="#E0354F"/>
                    <text x="48" y="124" fill="#8A909E" font-size="11" font-family="UNLXCK Mono, monospace">GPP</text>
                    <text x="145" y="124" fill="#8A909E" font-size="11" font-family="UNLXCK Mono, monospace">SPP</text>
                    <text x="230" y="124" fill="#E0354F" font-size="11" font-family="UNLXCK Mono, monospace" font-weight="bold">TAPER</text>
                  </svg>
                  <div class="mono" style="display:flex;gap:36px;padding-top:20px;font-size:24px;letter-spacing:0.08em;">
                    <span style="color:#F5F6F8;">— TRAINING VOLUME</span>
                    <span style="color:#E0354F;">— FIGHT-NIGHT SHARPNESS</span>
                  </div>
                </div>
              </div>

              <div class="mono" style="border-top:2px solid rgba(255,255,255,0.12);padding-top:22px;display:flex;justify-content:space-between;font-size:26px;letter-spacing:0.15em;color:#8A909E;">
                <span>8-WEEK CAMP</span>
                <span style="color:#E0354F;">SWIPE →</span>
              </div>
            </div>
            """,
            False,
        )

    # 6. T4: Natural Product UI Frame (White UNLXCK Graffiti + 3D Slender Titanium Black iPhone)
    backdrop = str(slide.get("backdrop") or "whitegraffiti").lower()
    is_light = backdrop == "whitegraffiti"
    img_rel = str(slide.get("img") or "coach-tour/alerts.webp")
    img_uri = _file_uri(resolve_asset_file(img_rel, uploads_dir))
    is_landscape = bool(slide.get("landscape")) or "laptop-calendar" in img_rel

    kicker = _esc(slide.get("kicker") or "COACH WORKSPACE")
    headline = _esc(slide.get("headline") or "")
    sub = _esc(slide.get("sub") or "")

    if is_light:
        white_bg_uri = _file_uri(resolve_asset_file("media/white_graffiti.webp", uploads_dir))
        backdrop_html = f'<img src="{white_bg_uri}" alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;" />'
        canvas_bg = "#F0EFEA"
        k_col = "#C8102E"
        h_col = "#0B0C0E"
        sub_col = "#4A4D55"
        chassis_extra = "phone-3d-chassis-light"
        vignette_html = ""
    else:
        backdrop_html = """
        <div style="position:absolute;inset:0;background:#050506;background-image:radial-gradient(ellipse 80% 45% at 50% 0%, rgba(224,53,79,0.16), transparent 65%), radial-gradient(circle at 50% 100%, rgba(255,255,255,0.04), transparent 55%);"></div>
        <div style="position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(to right, transparent, rgba(224,53,79,0.55), transparent);"></div>
        <div style="position:absolute;bottom:24px;left:50%;transform:translateX(-50%);width:820px;height:820px;border-radius:999px;background:radial-gradient(circle, rgba(224,53,79,0.22) 0%, rgba(255,255,255,0.045) 42%, transparent 72%);filter:blur(48px);"></div>
        """
        canvas_bg = "#050506"
        k_col = "#E0354F"
        h_col = "#F5F6F8"
        sub_col = "#9BA1AE"
        chassis_extra = ""
        vignette_html = '<div style="position:absolute;left:0;right:0;bottom:0;height:140px;background:linear-gradient(to top, #050506, rgba(5,5,6,0.65), transparent);z-index:20;pointer-events:none;"></div>'

    if is_landscape:
        device_html = f"""
        <div class="phone-3d-stage" style="position:relative;z-index:10;flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px 56px 64px;">
          <div style="width:100%;border-radius:28px;overflow:hidden;border:3px solid rgba(255,255,255,0.25);background:#08090B;transform:rotateX(7deg) rotateY(-8deg);box-shadow:28px 54px 96px rgba(0,0,0,0.45);">
            <img src="{img_uri}" alt="" class="oled-screen" style="width:100%;height:auto;display:block;" />
          </div>
          <p style="margin-top:34px;font-size:30px;color:{sub_col};text-align:center;max-width:860px;line-height:1.35;">{sub}</p>
        </div>
        """
    else:
        device_html = f"""
        <div class="phone-3d-stage" style="position:relative;z-index:10;flex:1;min-height:0;display:flex;align-items:flex-start;justify-content:center;padding-top:26px;overflow:hidden;">
          <div class="phone-3d-assembly" style="width:646px;height:1260px;flex-shrink:0;">
            <div class="phone-3d-chassis {chassis_extra}" style="width:100%;height:100%;display:flex;flex-direction:column;position:relative;">
              <div style="position:absolute;right:-19px;top:240px;width:5px;height:110px;border-radius:0 4px 4px 0;background:#4A5060;"></div>
              <div class="phone-3d-inner-glass">
                <div style="height:46px;background:#0D0E11;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                  <div style="width:130px;height:18px;border-radius:999px;background:#171A22;border:1.5px solid rgba(255,255,255,0.10);"></div>
                </div>
                <div style="position:relative;flex:1;min-height:0;overflow:hidden;background:#0D0E11;">
                  <img src="{img_uri}" alt="" class="oled-screen" style="width:100%;height:100%;object-fit:contain;object-position:top center;" />
                  <div class="glass-sheen" style="position:absolute;inset:0;pointer-events:none;"></div>
                </div>
              </div>
            </div>
          </div>
        </div>
        """

    return (
        f"""
        <div style="position:relative;width:1080px;height:1350px;background:{canvas_bg};overflow:hidden;display:flex;flex-direction:column;justify-content:space-between;">
          {backdrop_html}
          <div style="position:relative;z-index:10;padding:56px 62px 14px;display:flex;flex-direction:column;gap:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="mono" style="font-size:28px;letter-spacing:0.15em;text-transform:uppercase;color:{k_col};font-weight:700;">{kicker}</span>
              <img src="{logo_uri}" alt="" style="width:48px;height:48px;border-radius:8px;background:#000;padding:3px;" />
            </div>
            <h1 class="din-head" style="font-size:66px;color:{h_col};">{headline}</h1>
          </div>
          {device_html}
          {vignette_html}
        </div>
        """,
        is_light,
    )


def build_slide_html(slide: dict[str, Any], uploads_dir: Path | None = None) -> str:
    inner, _ = _render_inner_4x5(slide, uploads_dir=uploads_dir)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>{_base_css()}</style>
</head>
<body style="width:1080px;height:1350px;">
  {inner}
</body>
</html>
"""


def build_reel_cover_html(slide: dict[str, Any], uploads_dir: Path | None = None) -> str:
    """Build 1080x1920 (9:16) Reel cover keeping the entire 1080x1350 4:5 grid crop centered cleanly."""
    inner, is_light = _render_inner_4x5(slide, uploads_dir=uploads_dir)
    outer_bg = "#EAE8E1" if is_light else "#050506"
    bar_col = "rgba(11,12,14,0.35)" if is_light else "rgba(245,246,248,0.35)"
    accent = "#C8102E" if is_light else "#E0354F"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>{_base_css()}</style>
</head>
<body style="width:1080px;height:1920px;background:{outer_bg};position:relative;overflow:hidden;">
  <div class="mono" style="position:absolute;top:110px;left:64px;right:64px;display:flex;justify-content:space-between;align-items:center;font-size:24px;letter-spacing:0.18em;color:{bar_col};">
    <span>UNLXCK // REEL</span>
    <span style="color:{accent};">● PERFORMANCE TECH</span>
  </div>
  <div style="position:absolute;top:285px;left:0;width:1080px;height:1350px;overflow:hidden;">
    {inner}
  </div>
  <div class="mono" style="position:absolute;bottom:110px;left:64px;right:64px;display:flex;justify-content:space-between;align-items:center;font-size:24px;letter-spacing:0.18em;color:{bar_col};">
    <span>@UNLXCKPERFORMANCE</span>
    <span>UNLXCK.COM/COACHES</span>
  </div>
</body>
</html>
"""


def build_story_html(slide: dict[str, Any], uploads_dir: Path | None = None) -> str:
    """Build static 1080x1920 (9:16) Instagram Story HTML for ONE TO WATCH or SHORT REMINDER."""
    kind = str(slide.get("kind") or "story-one-to-watch")
    logo_uri = _file_uri(resolve_asset_file("unlxck-logo.png", uploads_dir))

    # 1. ONE TO WATCH / COACH SPOTLIGHT — background only (no photo frame, no @handle).
    # Built so the user can drop their own athlete/coach photo/repost & @mention sticker in Instagram Stories.
    if kind == "story-one-to-watch":
        spotlight_label = _esc(str(slide.get("headline") or "").strip() or "ONE TO WATCH")
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>{_base_css()}</style>
</head>
<body style="width:1080px;height:1920px;background:#030304;position:relative;overflow:hidden;">
  <!-- Ultra-subtle ambient obsidian depth & edge micro-grid (center stays pure dark for reposts) -->
  <div style="position:absolute;inset:0;background:radial-gradient(ellipse 75% 42% at 50% 0%, rgba(224,53,79,0.09) 0%, transparent 65%), radial-gradient(ellipse 70% 35% at 50% 100%, rgba(255,255,255,0.045) 0%, transparent 68%);"></div>
  <div class="bg-grid-hud" style="position:absolute;inset:0;opacity:0.28;-webkit-mask-image:radial-gradient(ellipse 80% 72% at 50% 50%, transparent 38%, black 100%);mask-image:radial-gradient(ellipse 80% 72% at 50% 50%, transparent 38%, black 100%);"></div>

  <!-- Subtle 1px HUD corner brackets (positioned inside Instagram Story visible frame) -->
  <div style="position:absolute;top:210px;left:64px;width:32px;height:32px;border-top:1.5px solid rgba(224,53,79,0.68);border-left:1.5px solid rgba(224,53,79,0.68);"></div>
  <div style="position:absolute;top:210px;right:64px;width:32px;height:32px;border-top:1.5px solid rgba(255,255,255,0.18);border-right:1.5px solid rgba(255,255,255,0.18);"></div>
  <div style="position:absolute;bottom:140px;left:64px;width:32px;height:32px;border-bottom:1.5px solid rgba(255,255,255,0.18);border-left:1.5px solid rgba(255,255,255,0.18);"></div>
  <div style="position:absolute;bottom:140px;right:64px;width:32px;height:32px;border-bottom:1.5px solid rgba(224,53,79,0.68);border-right:1.5px solid rgba(224,53,79,0.68);"></div>

  <!-- Subtle side registration ticks -->
  <div style="position:absolute;left:64px;top:50%;transform:translateY(-50%);width:14px;height:1.5px;background:rgba(255,255,255,0.14);"></div>
  <div style="position:absolute;right:64px;top:50%;transform:translateY(-50%);width:14px;height:1.5px;background:rgba(255,255,255,0.14);"></div>

  <!-- Top UNLXCK logo mark + tagline cleared below Instagram header & Watch Full Reel bar -->
  <div style="position:absolute;top:248px;left:0;right:0;display:flex;flex-direction:column;align-items:center;gap:12px;">
    <img src="{logo_uri}" alt="" style="width:38px;height:38px;border-radius:7px;opacity:0.42;" />
    <div class="mono" style="font-size:19px;letter-spacing:0.26em;text-transform:uppercase;color:rgba(245,246,248,0.42);">
      UNLXCK YOUR POTENTIAL
    </div>
  </div>

  <!-- Open center space intentionally left completely clear for athlete/coach photo/repost & @mention sticker -->

  <!-- Bottom lockup: clean, crisp, subtle optical edge (ONE TO WATCH / COACH SPOTLIGHT) -->
  <div style="position:absolute;bottom:250px;left:64px;right:64px;display:flex;flex-direction:column;align-items:center;gap:18px;">
    <div style="display:flex;align-items:center;justify-content:center;gap:24px;width:100%;">
      <div style="width:56px;height:1px;background:linear-gradient(to left, rgba(224,53,79,0.55), transparent);"></div>
      <div style="font-family:'UNLXCK Sans',-apple-system,BlinkMacSystemFont,sans-serif;font-weight:700;font-size:52px;letter-spacing:0.12em;text-transform:uppercase;color:#F5F6F8;text-align:center;line-height:1;text-shadow:-1px 0 0 rgba(224,53,79,0.38), 1px 0 0 rgba(75,227,255,0.28), 0 6px 24px rgba(0,0,0,0.75);">
        {spotlight_label}
      </div>
      <div style="width:56px;height:1px;background:linear-gradient(to right, rgba(224,53,79,0.55), transparent);"></div>
    </div>
    <div style="width:44px;height:1.5px;background:rgba(224,53,79,0.55);border-radius:1px;"></div>
  </div>
</body>
</html>
"""

    # 2. SHORT REMINDER — redesigned in UNLXCK's Corner Telemetry brand aesthetic
    bg_img = str(slide.get("img") or "").strip()
    use_obsidian = (not bg_img) or bg_img.lower() == "obsidian"
    if use_obsidian:
        bg_layer = """
          <div style="position:absolute;inset:0;background:#060709;background-image:radial-gradient(ellipse 80% 50% at 50% 35%, rgba(224,53,79,0.20) 0%, transparent 68%), radial-gradient(circle at 20% 85%, rgba(255,255,255,0.05) 0%, transparent 55%);"></div>
        """
    else:
        img_uri = _file_uri(resolve_asset_file(bg_img, uploads_dir))
        framing = _img_framing_style(slide, default_x=50.0, default_y=50.0)
        bg_layer = f'<img src="{img_uri}" alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;{framing}filter:contrast(1.08) saturate(0.82) brightness(0.72);" />'
    heading = _esc(slide.get("kicker") or "SHORT REMINDER")
    opening = _esc(slide.get("headline") or "").replace("\n", "<br />")
    body = _esc(slide.get("body") or slide.get("sub") or "").replace("\n", "<br />")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>{_base_css()}</style>
</head>
<body style="width:1080px;height:1920px;background:#050506;position:relative;overflow:hidden;">
  <!-- Cinematic combat photography or obsidian studio backdrop -->
  {bg_layer}
  <div style="position:absolute;inset:0;background:radial-gradient(ellipse 85% 60% at 50% 48%, rgba(5,5,6,0.22) 0%, rgba(5,5,6,0.78) 72%, rgba(5,5,6,0.95) 100%);"></div>
  <div style="position:absolute;inset:0;background:linear-gradient(to bottom, rgba(5,5,6,0.88) 0%, rgba(5,5,6,0.28) 26%, rgba(5,5,6,0.48) 62%, rgba(5,5,6,0.95) 100%);"></div>
  <div class="bg-grid-hud" style="position:absolute;inset:0;opacity:0.20;"></div>

  <!-- 1px HUD corner brackets -->
  <div style="position:absolute;top:110px;left:64px;width:36px;height:36px;border-top:2px solid rgba(224,53,79,0.92);border-left:2px solid rgba(224,53,79,0.92);"></div>
  <div style="position:absolute;top:110px;right:64px;width:36px;height:36px;border-top:2px solid rgba(255,255,255,0.28);border-right:2px solid rgba(255,255,255,0.28);"></div>
  <div style="position:absolute;bottom:110px;left:64px;width:36px;height:36px;border-bottom:2px solid rgba(255,255,255,0.28);border-left:2px solid rgba(255,255,255,0.28);"></div>
  <div style="position:absolute;bottom:110px;right:64px;width:36px;height:36px;border-bottom:2px solid rgba(224,53,79,0.92);border-right:2px solid rgba(224,53,79,0.92);"></div>

  <!-- Safe-zone editorial layout -->
  <div style="position:relative;z-index:10;width:100%;height:100%;padding:160px 84px 160px;display:flex;flex-direction:column;justify-content:space-between;">
    <!-- Top brand bar -->
    <div style="display:flex;align-items:center;justify-content:space-between;">
      <div style="display:flex;align-items:center;gap:14px;">
        <span style="display:inline-block;width:10px;height:10px;border-radius:999px;background:#E0354F;"></span>
        <span class="mono" style="font-size:24px;letter-spacing:0.20em;text-transform:uppercase;color:#F5F6F8;">{heading}</span>
      </div>
      <img src="{logo_uri}" alt="" style="width:52px;height:52px;border-radius:10px;box-shadow:0 0 0 1px rgba(255,255,255,0.14);" />
    </div>

    <!-- Center editorial message -->
    <div style="display:flex;flex-direction:column;gap:40px;max-width:912px;">
      <div style="display:flex;flex-direction:column;gap:28px;">
        <div style="width:84px;height:5px;background:#E0354F;"></div>
        <h1 class="din-head" style="font-size:84px;line-height:0.98;letter-spacing:0.015em;color:#F5F6F8;text-transform:uppercase;text-shadow:0 8px 34px rgba(0,0,0,0.75);">
          {opening}
        </h1>
      </div>

      <div style="border-left:4px solid rgba(224,53,79,0.88);padding:24px 30px;background:rgba(12,13,17,0.74);border-top:1px solid rgba(255,255,255,0.08);border-right:1px solid rgba(255,255,255,0.08);border-bottom:1px solid rgba(255,255,255,0.08);backdrop-filter:blur(8px);">
        <p style="font-family:'UNLXCK Sans',sans-serif;font-weight:500;font-size:40px;line-height:1.42;color:rgba(245,246,248,0.92);">
          {body}
        </p>
      </div>
    </div>

    <!-- Bottom telemetry footer -->
    <div style="border-top:1px solid rgba(255,255,255,0.16);padding-top:24px;display:flex;align-items:center;justify-content:space-between;">
      <span class="mono" style="font-size:21px;letter-spacing:0.18em;color:#8A909E;">@UNLXCKPERFORMANCE</span>
      <span class="mono" style="font-size:21px;letter-spacing:0.18em;color:#E0354F;">UNLXCK.COM</span>
    </div>
  </div>
</body>
</html>
"""


