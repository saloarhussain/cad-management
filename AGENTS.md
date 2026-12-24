# Workspace AGENTS.md

## Luckjary Haute Atelier Project Guidelines
All development on the `luckjary` application must follow the Design System in [LUCKJARY_DESIGN_SYSTEM.md](file:///c:/Users/Asusr/.gemini/antigravity/scratch/cad-management-app/luckjary/LUCKJARY_DESIGN_SYSTEM.md):
- **Serif Headings**: `Cormorant Garamond` with pure white `#ffffff` text.
- **UI & Interface**: `Plus Jakarta Sans`.
- **Telemetry & Numbers**: `JetBrains Mono` with Indian Rupee (`₹`).
- **Primary Buttons**: Emerald `#10b981` background with `#07080a !important;` pitch-black text, `glow-emerald`, and zero underlines.
- **Secondary Buttons**: Obsidian `#171920` surface with `#e5e5e5` text and 1px `#21242d` border.
- **Zero Underline Policy**: No link or button underlines on hover or active states.

## CADONCE Dashboard Guidelines
- The CADONCE web application is **fully migrated to Python (FastAPI + Jinja2)** located exclusively at `prism_logic/cad-dashboard-python`.
- The legacy Next.js app (`prism_logic/cad-dashboard-app`) has been removed — always search and edit files under `prism_logic/cad-dashboard-python` directly (templates in `app/templates/`, services in `app/services/`, static assets in `app/static/`).
