"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { useSidebar } from "@/components/SidebarContext";

const TRAIL_STORAGE_KEY = "cadonce_breadcrumb_trail";

const SEGMENT_LABELS: Record<string, string> = {
  designer: "Workstation",
  profile: "Profile",
  projects: "Projects",
  new: "New",
  edit: "Edit",
  request: "Request",
  "sample-brief": "Sample Brief",
  viewport: "Viewport",
  explore: "Explore",
  team: "Team",
  clients: "Clients",
  inbox: "Inbox",
  compose: "Compose",
  transfer: "Transfers",
  "gst-table-13": "GST Table 13",
  settings: "Settings",
  render: "Render",
  portfolio: "Portfolio",
  pricing: "Pricing",
  support: "Support",
  admin: "Admin",
  analytics: "Analytics",
  brief: "Brief",
  products: "Products",
};

function formatSegmentLabel(segment: string): { label: string; title?: string } {
  const known = SEGMENT_LABELS[segment.toLowerCase()];
  if (known) return { label: known };

  const decoded = decodeURIComponent(segment);
  const looksLikeId =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(decoded) ||
    (/^[a-z0-9_-]{14,}$/i.test(decoded) && /\d/.test(decoded));

  if (looksLikeId) {
    return {
      label: `#${decoded.slice(0, 8)}`,
      title: decoded,
    };
  }

  return {
    label: decoded
      .replace(/[-_]+/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase()),
  };
}

function splitPath(path: string): string[] {
  return path.split("/").filter(Boolean);
}

function isSegmentPrefix(prefix: string[], full: string[]): boolean {
  if (prefix.length > full.length) return false;
  return prefix.every((seg, idx) => seg === full[idx]);
}

export const PageBreadcrumbs: React.FC = () => {
  const pathname = usePathname() || "/";
  const { isDesigner } = useAuth();
  const { isCollapsed } = useSidebar();
  const [trailSegments, setTrailSegments] = useState<string[]>([]);

  const rootHref = isDesigner ? "/designer" : "/";
  const rootLabel = isDesigner ? "Workstation" : "Home";
  const currentSegments = useMemo(() => splitPath(pathname), [pathname]);

  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(TRAIL_STORAGE_KEY);
      const saved = raw ? (JSON.parse(raw) as string[]) : [];
      const validSaved = Array.isArray(saved) ? saved.filter((s) => typeof s === "string") : [];

      if (currentSegments.length === 0) {
        // Visiting root "/" keeps previous trail so user can step back forward into it
        if (validSaved.length > 0) {
          // eslint-disable-next-line react-hooks/set-state-in-effect
          setTrailSegments(validSaved);
          return;
        }
        setTrailSegments([]);
        return;
      }

      if (isSegmentPrefix(currentSegments, validSaved)) {
        // User navigated back up the same path; keep deeper segments as clickable forward links
        setTrailSegments(validSaved);
      } else {
        setTrailSegments(currentSegments);
        sessionStorage.setItem(TRAIL_STORAGE_KEY, JSON.stringify(currentSegments));
      }
    } catch {
      setTrailSegments(currentSegments);
    }
  }, [currentSegments]);

  const effectiveSegments = useMemo(() => {
    if (
      trailSegments.length > currentSegments.length &&
      isSegmentPrefix(currentSegments, trailSegments)
    ) {
      return trailSegments;
    }
    return currentSegments;
  }, [currentSegments, trailSegments]);

  // Avoid duplicating root when designer is at /designer
  const displaySegments = useMemo(() => {
    const startIdx = isDesigner && effectiveSegments[0] === "designer" ? 1 : 0;
    return effectiveSegments.slice(startIdx).map((seg, relIdx) => {
      const absIdx = startIdx + relIdx;
      const href = `/${effectiveSegments.slice(0, absIdx + 1).join("/")}`;
      const isCurrent = absIdx === currentSegments.length - 1;
      const isForward = absIdx >= currentSegments.length;
      const { label, title } = formatSegmentLabel(seg);
      return { href, label, title, isCurrent, isForward };
    });
  }, [effectiveSegments, currentSegments.length, isDesigner]);

  const isAtRoot =
    pathname === "/" || (isDesigner && pathname === "/designer");

  return (
    <nav
      aria-label="Page path"
      className={`fixed top-16 left-0 w-full ${
        isCollapsed
          ? "md:left-20 md:w-[calc(100%-5rem)]"
          : "md:left-64 md:w-[calc(100%-16rem)]"
      } z-[180] h-10 flex items-center px-4 sm:px-6 lg:px-8 bg-[#0c0a04]/85 border-b border-white/[0.06] backdrop-blur-md transition-all duration-300`}
    >
      <ol className="flex items-center gap-1.5 text-[11px] font-medium whitespace-nowrap overflow-x-auto no-scrollbar min-w-0">
        <li className="flex items-center shrink-0">
          {isAtRoot ? (
            <span
              className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-white/[0.06] text-[#F59E0B] font-semibold"
              aria-current="page"
            >
              <span className="material-symbols-outlined text-[14px]">home</span>
              <span>{rootLabel}</span>
            </span>
          ) : (
            <Link
              href={rootHref}
              className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-neutral-400 hover:text-white hover:bg-white/[0.06] transition-colors"
            >
              <span className="material-symbols-outlined text-[14px]">home</span>
              <span>{rootLabel}</span>
            </Link>
          )}
        </li>

        {displaySegments.map((crumb) => (
          <li key={crumb.href} className="flex items-center gap-1.5 shrink-0">
            <span
              className="text-neutral-600 select-none text-xs leading-none"
              aria-hidden="true"
            >
              /
            </span>
            {crumb.isCurrent ? (
              <span
                title={crumb.title}
                aria-current="page"
                className="px-2 py-0.5 rounded-md bg-[#F59E0B]/10 border border-[#F59E0B]/20 text-[#F59E0B] font-semibold"
              >
                {crumb.label}
              </span>
            ) : (
              <Link
                href={crumb.href}
                title={crumb.title || (crumb.isForward ? `Go forward to ${crumb.label}` : `Go back to ${crumb.label}`)}
                className={`px-2 py-0.5 rounded-md transition-colors ${
                  crumb.isForward
                    ? "text-neutral-500 hover:text-[#F59E0B] hover:bg-white/[0.05] italic"
                    : "text-neutral-400 hover:text-white hover:bg-white/[0.06]"
                }`}
              >
                {crumb.label}
              </Link>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
};

export default PageBreadcrumbs;
