import copy
import json
import threading
import time
from typing import Any, Dict, List
from app.supabase_client import SupabaseError, sb

CONFIG_BUCKET = "portfolio-assets"
CONFIG_FALLBACK_BUCKET = "file-transfers"
CONFIG_PATH = "site-config/homepage.json"
CACHE_TTL_SECONDS = 15.0

_cache_lock = threading.Lock()
_cached_config: Dict[str, Any] = {}
_cached_at: float = 0.0

DEFAULT_SECTION_ORDER: List[str] = [
    "hero",
    "software",
    "features",
    "industries",
    "workflow",
    "spotlight",
    "footer",
]

DEFAULT_SECTION_LAYOUT: Dict[str, Any] = {
    "widthMode": "global",  # "global" | "boxed" | "full"
    "maxWidth": 1280,       # px (when widthMode == "boxed")
    "minHeight": 0,         # px (0 = auto)
    "padTop": 0,            # px (0 = global sectionSpacing)
    "padBottom": 0,         # px (0 = global sectionSpacing)
    "padX": 0,              # px (0 = global sidePadding)
    "align": "",            # "" | "left" | "center" | "right"
    "columns": 0,           # 0 = default (1-4 for grids)
    "mediaHeight": 0,       # px (0 = default for image sections)
    "bgColor": "",          # optional section background override
    "hideMobile": False,
    "hideDesktop": False,
}

DEFAULT_HOMEPAGE_CONFIG: Dict[str, Any] = {
    "version": 2,
    "theme": {
        "primaryColor": "#F59E0B",
        "secondaryColor": "#2DD4BF",
        "backgroundColor": "#090806",
        "cardColor": "#141312",
        "buttonRadius": 16,
        "cardRadius": 24,
        "containerWidth": 1280,
        "fullWidth": False,
        "sidePadding": 32,
        "fontScale": 100,
        "sectionSpacing": "normal",
        "customCss": "",
    },
    "layout": {
        "brand": {**DEFAULT_SECTION_LAYOUT},
        "hero": {**DEFAULT_SECTION_LAYOUT, "mediaHeight": 520},
        "software": {**DEFAULT_SECTION_LAYOUT},
        "features": {**DEFAULT_SECTION_LAYOUT, "columns": 3},
        "industries": {**DEFAULT_SECTION_LAYOUT, "columns": 4, "mediaHeight": 220},
        "workflow": {**DEFAULT_SECTION_LAYOUT, "columns": 4},
        "spotlight": {**DEFAULT_SECTION_LAYOUT, "mediaHeight": 340},
        "footer": {**DEFAULT_SECTION_LAYOUT},
    },
    "brand": {
        "prefix": "CAD",
        "accent": "ONCE",
        "tagline": "Precision CAD Management Platform",
        "logoUrl": "",
        "pageTitle": "CADONCE | Precision CAD Management Platform",
        "navLinks": [
            {"label": "Features", "url": "#features"},
            {"label": "Industries", "url": "#industries"},
            {"label": "Workflow", "url": "#workflow"},
            {"label": "Explore", "url": "/explore"},
            {"label": "Pricing", "url": "/pricing"},
            {"label": "Transfers", "url": "/transfer"},
        ],
    },
    "sectionOrder": list(DEFAULT_SECTION_ORDER),
    "visibility": {k: True for k in DEFAULT_SECTION_ORDER},
    "hero": {
        "badge": "0% Commission • All-in-One CAD Studio OS",
        "headlineStart": "Command Your",
        "headlineHighlight": "CAD Studio",
        "headlineEnd": "& 3D Pipeline",
        "subtitle": (
            "Built for Jewelry, Mechanical, Civil, and Interior CAD teams. "
            "Collect AI-parsed client briefs & gem certificates, inspect 3D models, "
            "issue GST Table 13 invoices, manage designers, and deliver large CAD files securely."
        ),
        "primaryCtaLabel": "Launch Organization",
        "primaryCtaUrl": "/auth/signup",
        "secondaryCtaLabel": "Explore Marketplace",
        "secondaryCtaUrl": "/explore",
        "metrics": [
            {"value": "0%", "label": "Platform Cut", "color": "primary"},
            {"value": "1 GB", "label": "Chunked Transfers", "color": "secondary"},
            {"value": "0.01mm", "label": "CAD Precision", "color": "white"},
        ],
        "disciplines": [
            {
                "key": "jewelry",
                "tabLabel": "Jewelry",
                "image": "/static/images/jewelry_clean.png",
                "kicker": "Jewelry CAD",
                "title": "High-Fidelity Jewelry Modeling",
                "subtitle": "Micro-pavé settings, AI gem cert parsing & casting-ready exports",
                "stats": [
                    {"label": "Tolerance", "value": "0.01mm"},
                    {"label": "Formats", "value": "3DM / STL"},
                    {"label": "AI Intake", "value": "GIA / IGI"},
                ],
            },
            {
                "key": "mechanical",
                "tabLabel": "Mechanical",
                "image": "/static/images/mechanical_hybrid.png",
                "kicker": "Mechanical & Tooling",
                "title": "Precision Industrial Engineering",
                "subtitle": "Complex assemblies, tight tolerances & encrypted blueprint handoff",
                "stats": [
                    {"label": "Accuracy", "value": "1:1"},
                    {"label": "Transfers", "value": "Chunked 1GB"},
                    {"label": "Platform Cut", "value": "0%"},
                ],
            },
            {
                "key": "civil",
                "tabLabel": "Civil & BIM",
                "image": "/static/images/civil_hybrid.png",
                "kicker": "Civil & BIM",
                "title": "Structural Drafting & Coordination",
                "subtitle": "Link architects, engineers, and drafting teams in one shared workspace",
                "stats": [
                    {"label": "Workflow", "value": "Multi-Team"},
                    {"label": "Client CRM", "value": "Built-In"},
                    {"label": "Invoicing", "value": "GST T-13"},
                ],
            },
            {
                "key": "interior",
                "tabLabel": "Interior",
                "image": "/static/images/interior_hybrid.png",
                "kicker": "Interior Architecture",
                "title": "Custom Millwork & Lighting Plans",
                "subtitle": "Accelerate client approvals with 3D previews and structured briefs",
                "stats": [
                    {"label": "Reviews", "value": "2× Faster"},
                    {"label": "Collab", "value": "Real-Time"},
                    {"label": "Commission", "value": "0%"},
                ],
            },
        ],
    },
    "software": {
        "heading": "Built For Industry Workflows",
        "items": [
            {"name": "Rhino 3D", "logo": "/static/images/rhino-logo.png"},
            {"name": "MatrixGold", "logo": "/static/images/matrixgold-logo.png"},
            {"name": "JewelCAD", "logo": "/static/images/jewelcad-logo.webp"},
            {"name": "SolidWorks", "logo": "/static/images/solidworks-logo.png"},
            {"name": "Blender", "logo": "/static/images/blender-logo.png"},
            {"name": "ZBrush", "logo": "/static/images/zbrush-logo.jpg"},
            {"name": "KeyShot", "logo": "/static/images/keyshot-logo.jpg"},
        ],
    },
    "features": {
        "eyebrow": "Everything Your Studio Needs",
        "titleStart": "One Platform.",
        "titleHighlight": "Every Tool.",
        "subtitle": (
            "Replace spreadsheets, scattered chat threads, and expiring download links "
            "with a purpose-built operating system for CAD studios."
        ),
        "items": [
            {
                "icon": "auto_awesome",
                "color": "teal",
                "title": "AI Gem Certificate Intake",
                "badge": "NEW",
                "description": (
                    "Share private client links. Clients upload GIA, IGI, HRD, or GRS certificates "
                    "and AI automatically extracts shape, carat, mm size, clarity, and girdle specs."
                ),
            },
            {
                "icon": "view_in_ar",
                "color": "amber",
                "title": "Interactive 3D CAD Viewport",
                "badge": "",
                "description": (
                    "Inspect Rhino .3DM, .STL, .OBJ, and glTF geometry directly inside the browser "
                    "with lighting, rotation, and rapid client review."
                ),
            },
            {
                "icon": "cloud_upload",
                "color": "cyan",
                "title": "Large-File Encrypted Transfers",
                "badge": "1 GB",
                "description": (
                    "Direct-to-cloud chunked uploads for heavy .3DM/.STL/.ZIP files with 7-day "
                    "signed links, optional USD paywall gates, and download tracking."
                ),
            },
            {
                "icon": "space_dashboard",
                "color": "amber",
                "title": "Studio Operations Dashboard",
                "badge": "",
                "description": (
                    "Real-time visibility into active jobs, deadlines, multi-currency revenue "
                    "(USD/INR/EUR/GBP), expenses, net profit, and designer payouts."
                ),
            },
            {
                "icon": "engineering",
                "color": "emerald",
                "title": "Master Designer Workstation",
                "badge": "",
                "description": (
                    "Give in-house and freelance designers a distraction-free workstation showing "
                    "assigned specs, references, deadlines, and payout status."
                ),
            },
            {
                "icon": "receipt_long",
                "color": "amber",
                "title": "GST Table 13 & Smart Invoicing",
                "badge": "",
                "description": (
                    "Auto-numbered GST invoices, one-click PDF printing, multi-currency conversion, "
                    "and export-ready Table 13 compliance reports."
                ),
            },
            {
                "icon": "badge",
                "color": "teal",
                "title": "Client CRM & Private Portals",
                "badge": "",
                "description": (
                    "Centralized client dossiers with order history, custom intake links, instant "
                    "notifications, and structured production spec cards."
                ),
            },
            {
                "icon": "chat",
                "color": "emerald",
                "title": "Integrated Inbox & Chat",
                "badge": "",
                "description": (
                    "Keep project updates, revisions, and client feedback tied to your studio "
                    "workflow—plus AI Banglish/Hinglish message translation."
                ),
            },
            {
                "icon": "photo_camera",
                "color": "purple",
                "title": "Render Studio & Marketplace",
                "badge": "",
                "description": (
                    "Launch renders, publish your portfolio, and explore/showcase 3D CAD assets "
                    "across the CADONCE marketplace with 0% commission."
                ),
            },
        ],
    },
    "industries": {
        "eyebrow": "Multi-Discipline Ready",
        "title": "Crafted For Every CAD Team",
        "ctaLabel": "Browse 3D Assets",
        "ctaUrl": "/explore",
        "items": [
            {
                "label": "Jewelry CAD",
                "color": "amber",
                "image": "/static/images/jewelry_hybrid_v2.png",
                "description": "Ring specs, stone sizing, wax-print tolerances, and AI lab cert extraction.",
            },
            {
                "label": "Mechanical & Tooling",
                "color": "cyan",
                "image": "/static/images/mechanical_hybrid.png",
                "description": "1:1 assemblies, STEP/IGES exchange, and strict revision control.",
            },
            {
                "label": "Civil & Architecture",
                "color": "emerald",
                "image": "/static/images/civil_hybrid.png",
                "description": "Structural coordination, large blueprint packages, and client approvals.",
            },
            {
                "label": "Interior Design",
                "color": "amber",
                "image": "/static/images/interior_hybrid.png",
                "description": "Bespoke millwork, lighting layouts, and photorealistic client walkthroughs.",
            },
        ],
    },
    "workflow": {
        "eyebrow": "How It Works",
        "title": "From Client Brief To Payout",
        "items": [
            {
                "step": "01",
                "title": "Client Submits Brief",
                "description": "Send a private intake link. Clients enter specs, upload references, or scan a gem certificate with AI.",
            },
            {
                "step": "02",
                "title": "Review & Assign",
                "description": "Receive instant notification, inspect structured spec cards, and assign the job to a CAD designer.",
            },
            {
                "step": "03",
                "title": "3D Viewport Review",
                "description": "Share interactive 3D previews and track revisions until dimensions and stone seats are approved.",
            },
            {
                "step": "04",
                "title": "Deliver & Invoice",
                "description": "Send up to 1 GB files via signed encrypted link (optional paywall) and generate a GST-ready invoice.",
            },
        ],
    },
    "spotlight": {
        "badge": "Built For Speed & Accuracy",
        "title": "Stop Re-Typing Client Briefs & Chasing Large Files",
        "description": (
            "Every project request converts automatically into a clean production spec sheet "
            "complete with AI-extracted gemstone grades, reference attachments, and direct designer "
            "assignment—keeping 100% of your revenue."
        ),
        "primaryLabel": "Create Free Account",
        "primaryUrl": "/auth/signup",
        "secondaryLabel": "View Pricing",
        "secondaryUrl": "/pricing",
        "image": "/static/images/cad_masterpiece_visual_1777626555943.png",
    },
    "footer": {
        "copyright": "© 2026 CADONCE. All rights reserved.",
        "links": [
            {"label": "Explore", "url": "/explore"},
            {"label": "Pricing", "url": "/pricing"},
            {"label": "Transfers", "url": "/transfer"},
            {"label": "Render", "url": "/render"},
            {"label": "Sign In", "url": "/auth/login"},
            {"label": "Sign Up", "url": "/auth/signup"},
        ],
    },
}


def _safe_url(val: Any, fallback: str = "#") -> str:
    s = str(val or "").strip()
    if not s:
        return fallback
    low = s.lower()
    if low.startswith(("javascript:", "data:", "vbscript:")):
        return fallback
    return s


def _normalize_config(raw: Any) -> Dict[str, Any]:
    """Merge arbitrary config dict cleanly onto DEFAULT_HOMEPAGE_CONFIG."""
    base = copy.deepcopy(DEFAULT_HOMEPAGE_CONFIG)
    if not isinstance(raw, dict):
        return base

    for section_key in ("theme", "brand", "hero", "software", "features", "industries", "workflow", "spotlight", "footer"):
        incoming = raw.get(section_key)
        if isinstance(incoming, dict):
            for k, v in incoming.items():
                base[section_key][k] = v

    # Normalize section order & visibility
    incoming_order = raw.get("sectionOrder")
    if isinstance(incoming_order, list):
        clean_order = [s for s in incoming_order if s in DEFAULT_SECTION_ORDER]
        for s in DEFAULT_SECTION_ORDER:
            if s not in clean_order:
                clean_order.append(s)
        base["sectionOrder"] = clean_order

    incoming_vis = raw.get("visibility")
    if isinstance(incoming_vis, dict):
        for s in DEFAULT_SECTION_ORDER:
            if s in incoming_vis:
                base["visibility"][s] = bool(incoming_vis[s])

    # Sanitize link URLs
    base["hero"]["primaryCtaUrl"] = _safe_url(base["hero"].get("primaryCtaUrl"), "/auth/signup")
    base["hero"]["secondaryCtaUrl"] = _safe_url(base["hero"].get("secondaryCtaUrl"), "/explore")
    base["industries"]["ctaUrl"] = _safe_url(base["industries"].get("ctaUrl"), "/explore")
    base["spotlight"]["primaryUrl"] = _safe_url(base["spotlight"].get("primaryUrl"), "/auth/signup")
    base["spotlight"]["secondaryUrl"] = _safe_url(base["spotlight"].get("secondaryUrl"), "/pricing")
    if isinstance(base["brand"].get("navLinks"), list):
        for item in base["brand"]["navLinks"]:
            if isinstance(item, dict):
                item["url"] = _safe_url(item.get("url"), "#")
    if isinstance(base["footer"].get("links"), list):
        for item in base["footer"]["links"]:
            if isinstance(item, dict):
                item["url"] = _safe_url(item.get("url"), "#")

    # Normalize per-section layout controls
    incoming_layout = raw.get("layout")
    if isinstance(incoming_layout, dict):
        for s_key in ("brand", *DEFAULT_SECTION_ORDER):
            s_in = incoming_layout.get(s_key)
            if isinstance(s_in, dict):
                target = base["layout"][s_key]
                wm = str(s_in.get("widthMode") or target["widthMode"]).lower()
                target["widthMode"] = wm if wm in ("global", "boxed", "full") else "global"
                al = str(s_in.get("align") or "").lower()
                target["align"] = al if al in ("", "left", "center", "right") else ""
                target["bgColor"] = str(s_in.get("bgColor") or "").strip()[:32]
                target["hideMobile"] = bool(s_in.get("hideMobile", False))
                target["hideDesktop"] = bool(s_in.get("hideDesktop", False))
                for num_key, lo, hi in (
                    ("maxWidth", 640, 2400),
                    ("minHeight", 0, 1400),
                    ("padTop", 0, 260),
                    ("padBottom", 0, 260),
                    ("padX", 0, 160),
                    ("columns", 0, 6),
                    ("mediaHeight", 0, 900),
                ):
                    if num_key in s_in:
                        try:
                            target[num_key] = max(lo, min(hi, int(s_in[num_key])))
                        except (TypeError, ValueError):
                            pass

    # Clamp numeric global styles
    for g_key, lo, hi, default_val in (
        ("buttonRadius", 0, 40, 16),
        ("cardRadius", 0, 48, 24),
        ("containerWidth", 720, 2200, 1280),
        ("sidePadding", 0, 120, 32),
        ("fontScale", 75, 135, 100),
    ):
        try:
            base["theme"][g_key] = max(lo, min(hi, int(base["theme"].get(g_key, default_val))))
        except (TypeError, ValueError):
            base["theme"][g_key] = default_val
    base["theme"]["fullWidth"] = bool(base["theme"].get("fullWidth", False))
    base["theme"]["customCss"] = str(base["theme"].get("customCss") or "")[:8000]

    if base["theme"].get("sectionSpacing") not in ("compact", "normal", "spacious"):
        base["theme"]["sectionSpacing"] = "normal"

    return base


def get_default_homepage_config() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_HOMEPAGE_CONFIG)


def load_homepage_config(force_refresh: bool = False) -> Dict[str, Any]:
    global _cached_config, _cached_at
    now = time.time()
    with _cache_lock:
        if not force_refresh and _cached_config and (now - _cached_at) < CACHE_TTL_SECONDS:
            return copy.deepcopy(_cached_config)

    raw_bytes = None
    for bucket in (CONFIG_BUCKET, CONFIG_FALLBACK_BUCKET):
        try:
            raw_bytes = sb.download_storage_file(bucket, CONFIG_PATH)
            if raw_bytes:
                break
        except SupabaseError:
            continue
        except Exception:
            continue

    parsed = None
    if raw_bytes:
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except Exception:
            parsed = None

    normalized = _normalize_config(parsed)
    with _cache_lock:
        _cached_config = copy.deepcopy(normalized)
        _cached_at = now
    return normalized


def save_homepage_config(raw_config: Dict[str, Any]) -> Dict[str, Any]:
    global _cached_config, _cached_at
    normalized = _normalize_config(raw_config)
    payload = json.dumps(normalized, ensure_ascii=False, indent=2).encode("utf-8")

    last_err = None
    saved = False
    for bucket in (CONFIG_BUCKET, CONFIG_FALLBACK_BUCKET):
        try:
            sb.upload_storage_file(bucket, CONFIG_PATH, payload, content_type="application/json")
            saved = True
            break
        except Exception as exc:
            last_err = exc
            continue

    if not saved:
        raise SupabaseError(f"Failed to persist homepage configuration: {last_err}")

    with _cache_lock:
        _cached_config = copy.deepcopy(normalized)
        _cached_at = time.time()
    return normalized


def reset_homepage_config() -> Dict[str, Any]:
    return save_homepage_config(DEFAULT_HOMEPAGE_CONFIG)
