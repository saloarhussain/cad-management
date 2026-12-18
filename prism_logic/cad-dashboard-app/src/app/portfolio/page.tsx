"use client";

import React, { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useAuth } from '@/components/AuthProvider';
import AuthGuard from '@/components/AuthGuard';
import { getDesignerPortfolio } from '@/app/actions';
import { DesignerPortfolioSkeleton } from '@/components/PortfolioSkeleton';

const ViewportCanvas = dynamic(() => import('@/components/viewport/ViewportCanvas'), {
  ssr: false,
  loading: () => (
    <div className="w-full h-full min-h-[340px] flex items-center justify-center bg-[#0a0b0d] text-[#F59E0B] rounded-2xl">
      <div className="flex flex-col items-center gap-3">
        <div className="w-9 h-9 border-2 border-[#F59E0B] border-t-transparent rounded-full animate-spin" />
        <p className="text-[10px] font-bold tracking-[0.2em] uppercase text-white/60">
          Initializing 3D Viewport
        </p>
      </div>
    </div>
  ),
});

interface PortfolioItem {
  id: string;
  designer_id?: string;
  title?: string;
  description?: string;
  category?: string;
  price?: number | string | null;
  images?: string[];
  created_at?: string;
  createdAt?: string;
}

interface CompletedProject {
  id: string;
  orderId?: string | number;
  title?: string;
  client?: string;
  status?: string;
  images?: string | string[];
  revisions?: any[];
  updated_at?: string;
  created_at?: string;
  date?: string;
}

interface ParsedMeta {
  category: string;
  software: string;
  cadFile: string;
  price: number | null;
  narrative: string;
}

const SOFTWARE_LOGOS: { match: string; logo: string }[] = [
  { match: 'rhino', logo: '/rhino-logo.png' },
  { match: 'matrix', logo: '/matrixgold-logo.png' },
  { match: 'solidworks', logo: '/solidworks-logo.png' },
  { match: 'blender', logo: '/blender-logo.png' },
  { match: 'zbrush', logo: '/zbrush-logo.jpg' },
  { match: 'keyshot', logo: '/keyshot-logo.jpg' },
  { match: 'jewelcad', logo: '/jewelcad-logo.webp' },
];

const FALLBACK_IMAGES = [
  '/jewelry_cad_masterpiece.png',
  '/jewelry_clean.png',
  '/mechanical_cad_masterpiece.png',
];

type SectionTab = 'all' | 'work' | 'history';
type ViewMode = 'grid' | 'compact' | 'list';

function getSoftwareLogo(name: string): string | null {
  const lower = name.toLowerCase();
  return SOFTWARE_LOGOS.find((s) => lower.includes(s.match))?.logo || null;
}

function getFallbackImage(seed: string | number): string {
  const str = String(seed || '0');
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = (hash * 31 + str.charCodeAt(i)) % FALLBACK_IMAGES.length;
  }
  return FALLBACK_IMAGES[Math.abs(hash) % FALLBACK_IMAGES.length];
}

function parseDescription(descStr?: string, rawPrice?: number | string | null): ParsedMeta {
  if (!descStr) {
    const numeric = rawPrice !== undefined && rawPrice !== null && rawPrice !== '' ? Number(rawPrice) : null;
    return {
      category: '',
      software: '',
      cadFile: '',
      price: numeric !== null && !Number.isNaN(numeric) && numeric > 0 ? numeric : null,
      narrative: '',
    };
  }

  const categoryMatch = descStr.match(/\[CATEGORY\]\s*(.*?)(?=\r?\n|\[|$)/i);
  const softwareMatch = descStr.match(/\[SOFTWARE\]\s*(.*?)(?=\r?\n|\[|$)/i);
  const cadFileMatch = descStr.match(/\[CAD_FILE\]\s*(.*?)(?=\r?\n|\[|$)/i);
  const priceMatch = descStr.match(/\[PRICE\]\s*\$?([0-9]+(?:\.[0-9]+)?)/i);

  const narrative = descStr
    .replace(/\[CATEGORY\].*?(?=\r?\n|$)/gi, '')
    .replace(/\[SOFTWARE\].*?(?=\r?\n|$)/gi, '')
    .replace(/\[CAD_FILE\].*?(?=\r?\n|$)/gi, '')
    .replace(/\[PRICE\].*?(?=\r?\n|$)/gi, '')
    .trim();

  const rawNum = rawPrice !== undefined && rawPrice !== null && rawPrice !== '' ? Number(rawPrice) : null;
  const tagNum = priceMatch?.[1] ? Number(priceMatch[1]) : null;
  const finalPrice =
    rawNum !== null && !Number.isNaN(rawNum) && rawNum > 0
      ? rawNum
      : tagNum !== null && !Number.isNaN(tagNum) && tagNum > 0
        ? tagNum
        : null;

  return {
    category: categoryMatch?.[1]?.trim() || '',
    software: softwareMatch?.[1]?.trim() || '',
    cadFile: cadFileMatch?.[1]?.trim() || '',
    price: finalPrice,
    narrative,
  };
}

function getFirstProjectImage(images?: string | string[]): string | null {
  if (!images) return null;
  if (Array.isArray(images)) return images.find((u) => typeof u === 'string' && u.trim().length > 4) || null;
  const first = images
    .split(',')
    .map((u) => u.trim())
    .find((u) => u.length > 4);
  return first || null;
}

function formatDate(dateStr?: string): string {
  if (!dateStr) return 'Recently added';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return 'Recently added';
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function SafeImage({
  src,
  alt,
  fallback,
  className = '',
}: {
  src?: string | null;
  alt: string;
  fallback: string;
  className?: string;
}) {
  const [imgSrc, setImgSrc] = useState(src || fallback);
  const [loaded, setLoaded] = useState(false);
  const imgRef = useRef<HTMLImageElement | null>(null);

  useEffect(() => {
    const next = src || fallback;
    setImgSrc(next);
    if (imgRef.current?.complete && imgRef.current?.naturalWidth > 0 && imgRef.current.currentSrc.endsWith(next)) {
      setLoaded(true);
    } else {
      setLoaded(false);
    }
  }, [src, fallback]);

  return (
    <>
      {!loaded && <div className="absolute inset-0 bg-[#111318] skeleton-shimmer" />}
      <img
        ref={imgRef}
        src={imgSrc}
        alt={alt}
        loading="lazy"
        onLoad={() => setLoaded(true)}
        onError={() => {
          if (imgSrc !== fallback) {
            setImgSrc(fallback);
          } else {
            setLoaded(true);
          }
        }}
        className={`${className} transition-opacity duration-500 ${loaded ? 'opacity-100' : 'opacity-0'}`}
      />
    </>
  );
}

export default function DesignerPortfolio() {
  const { user, isAuthenticated, isDesigner, organizationName } = useAuth();

  const [projects, setProjects] = useState<CompletedProject[]>([]);
  const [portfolioItems, setPortfolioItems] = useState<PortfolioItem[]>([]);
  const [username, setUsername] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [sectionTab, setSectionTab] = useState<SectionTab>('all');
  const [selectedCategory, setSelectedCategory] = useState('All');
  const [searchQuery, setSearchQuery] = useState('');
  const [viewMode, setViewMode] = useState<ViewMode>('grid');

  const [selectedItem, setSelectedItem] = useState<PortfolioItem | null>(null);
  const [activeMediaTab, setActiveMediaTab] = useState<'render' | '3d'>('render');
  const [activeImageIdx, setActiveImageIdx] = useState(0);

  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' } | null>(null);

  const showToast = useCallback((message: string, type: 'success' | 'error' = 'success') => {
    setToast({ message, type });
    setTimeout(() => {
      setToast((prev) => (prev?.message === message ? null : prev));
    }, 3200);
  }, []);

  useEffect(() => {
    let active = true;
    const loadData = async () => {
      setLoading(true);
      try {
        const res = await getDesignerPortfolio();
        if (!active) return;
        setProjects(Array.isArray(res.projects) ? res.projects : []);
        setPortfolioItems(Array.isArray(res.portfolioItems) ? res.portfolioItems : []);
        setUsername(res.username || null);
      } catch (err) {
        console.error('Failed to load portfolio data', err);
        if (active) showToast('Could not load portfolio data.', 'error');
      } finally {
        if (active) setLoading(false);
      }
    };

    if (isAuthenticated) {
      loadData();
    } else {
      setLoading(false);
    }
    return () => {
      active = false;
    };
  }, [isAuthenticated, showToast]);

  const enrichedItems = useMemo(() => {
    return portfolioItems.map((item) => ({
      item,
      meta: parseDescription(item.description, item.price),
    }));
  }, [portfolioItems]);

  const totalRevisions = useMemo(() => {
    return projects.reduce((sum, p) => sum + (Array.isArray(p.revisions) ? p.revisions.length : 0), 0);
  }, [projects]);

  const interactiveCount = useMemo(() => {
    return enrichedItems.filter((e) => Boolean(e.meta.cadFile)).length;
  }, [enrichedItems]);

  // Dynamic category tabs built from the user's real items
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    enrichedItems.forEach(({ item, meta }) => {
      const cat = (meta.category || item.category || 'CAD Design').trim();
      counts.set(cat, (counts.get(cat) || 0) + 1);
    });
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [enrichedItems]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return enrichedItems.filter(({ item, meta }) => {
      const cat = (meta.category || item.category || 'CAD Design').trim();
      if (selectedCategory !== 'All' && cat !== selectedCategory) return false;
      if (!q) return true;
      const hay = [item.title, cat, meta.software, meta.narrative]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [enrichedItems, selectedCategory, searchQuery]);

  const filteredProjects = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) =>
      [p.title, p.client, String(p.orderId || ''), p.status]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(q)
    );
  }, [projects, searchQuery]);

  const publicSlug = username || user?.id || '';
  const publicPath = publicSlug ? `/portfolio/${encodeURIComponent(publicSlug)}` : '/portfolio';

  const handleCopyProfileLink = async () => {
    try {
      const url = `${window.location.origin}${publicPath}`;
      await navigator.clipboard.writeText(url);
      showToast('Public portfolio link copied to clipboard');
    } catch {
      showToast('Failed to copy portfolio link', 'error');
    }
  };

  const handleCopyItemLink = async (item: PortfolioItem) => {
    try {
      const url = publicSlug
        ? `${window.location.origin}/portfolio/${encodeURIComponent(publicSlug)}/${encodeURIComponent(item.id)}`
        : `${window.location.origin}/portfolio`;
      await navigator.clipboard.writeText(url);
      showToast('Item share link copied');
    } catch {
      showToast('Failed to copy item link', 'error');
    }
  };

  const openModal = useCallback((item: PortfolioItem, initialTab: 'render' | '3d' = 'render') => {
    setSelectedItem(item);
    setActiveImageIdx(0);
    setActiveMediaTab(initialTab);
  }, []);

  const closeModal = useCallback(() => {
    setSelectedItem(null);
  }, []);

  useEffect(() => {
    if (!selectedItem) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeModal();
      const imgs = selectedItem.images || [];
      if (imgs.length > 1 && activeMediaTab === 'render') {
        if (e.key === 'ArrowRight') setActiveImageIdx((prev) => (prev + 1) % imgs.length);
        if (e.key === 'ArrowLeft') setActiveImageIdx((prev) => (prev - 1 + imgs.length) % imgs.length);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedItem, activeMediaTab, closeModal]);

  const displayName =
    organizationName ||
    user?.user_metadata?.full_name ||
    user?.user_metadata?.name ||
    (user?.email ? user.email.split('@')[0] : 'Studio');

  const showWork = sectionTab === 'all' || sectionTab === 'work';
  const showHistory = sectionTab === 'all' || sectionTab === 'history';

  if (loading) {
    return <DesignerPortfolioSkeleton />;
  }

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[#0b0c0e] text-[#e4e2e4] antialiased pb-28 relative overflow-x-hidden">
        {/* Subtle Ambient Background */}
        <div className="pointer-events-none fixed inset-0 overflow-hidden z-0">
          <div className="absolute -top-48 right-1/4 w-[640px] h-[640px] rounded-full bg-[#F59E0B]/[0.045] blur-[140px]" />
          <div className="absolute top-1/2 -left-40 w-[480px] h-[480px] rounded-full bg-[#2DD4BF]/[0.03] blur-[130px]" />
          <div
            className="absolute inset-0 opacity-[0.02]"
            style={{
              backgroundImage:
                'linear-gradient(rgba(255,255,255,0.6) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.6) 1px, transparent 1px)',
              backgroundSize: '48px 48px',
            }}
          />
        </div>

        {/* Toast Notification */}
        {toast && (
          <div
            className={`fixed bottom-20 md:bottom-8 right-6 z-[600] flex items-center gap-2.5 px-4 py-2.5 rounded-xl bg-[#16181d]/95 backdrop-blur-xl border shadow-[0_12px_40px_rgba(0,0,0,0.55)] animate-in fade-in slide-in-from-bottom-3 duration-200 ${
              toast.type === 'success' ? 'border-[#2DD4BF]/35 text-white' : 'border-red-500/35 text-red-300'
            }`}
          >
            <span
              className={`material-symbols-outlined text-[16px] ${
                toast.type === 'success' ? 'text-[#2DD4BF]' : 'text-red-400'
              }`}
            >
              {toast.type === 'success' ? 'check_circle' : 'error'}
            </span>
            <span className="text-xs font-semibold">{toast.message}</span>
            <button
              type="button"
              onClick={() => setToast(null)}
              className="ml-1 text-white/50 hover:text-white transition-colors cursor-pointer"
            >
              <span className="material-symbols-outlined text-[14px]">close</span>
            </button>
          </div>
        )}

        <div className="relative z-10 w-full max-w-[1680px] mx-auto px-4 sm:px-6 lg:px-8 pt-20 sm:pt-24 space-y-8">
          {/* Bento Hero Header & Real Stats */}
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Main Studio Identity & Actions Card */}
            <div className="lg:col-span-8 relative rounded-3xl overflow-hidden bg-[#121419] border border-white/[0.07] p-6 sm:p-8 lg:p-10 shadow-[0_24px_70px_rgba(0,0,0,0.4)] flex flex-col justify-between gap-8 group">
              <div className="pointer-events-none absolute -top-24 -right-24 w-80 h-80 rounded-full bg-[#F59E0B]/[0.08] blur-[100px] group-hover:bg-[#F59E0B]/[0.12] transition-colors duration-700" />
              <div className="pointer-events-none absolute -bottom-24 left-1/4 w-72 h-72 rounded-full bg-[#2DD4BF]/[0.05] blur-[90px]" />

              {/* Subtle right-side decorative studio preview artwork */}
              <div className="pointer-events-none hidden xl:block absolute right-0 top-0 bottom-0 w-72 overflow-hidden opacity-25">
                <img
                  src="/jewelry_clean.png"
                  alt=""
                  className="w-full h-full object-cover object-center"
                />
                <div className="absolute inset-0 bg-gradient-to-r from-[#121419] via-[#121419]/65 to-transparent" />
              </div>

              <div className="relative z-10 space-y-4">
                <div className="flex flex-wrap items-center gap-2.5">
                  <Link
                    href={isDesigner ? '/designer' : '/'}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-white/[0.04] hover:bg-white/[0.09] border border-white/[0.08] text-[10px] font-bold uppercase tracking-[0.16em] text-[#9ca3af] hover:text-white transition-colors"
                  >
                    <span className="material-symbols-outlined text-[14px]">arrow_back</span>
                    Dashboard
                  </Link>
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#F59E0B]/10 border border-[#F59E0B]/25 text-[10px] font-bold uppercase tracking-[0.16em] text-[#F59E0B]">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#F59E0B]" />
                    {isDesigner ? 'Designer Showcase' : 'Studio Showcase'}
                  </span>
                </div>

                <div>
                  <h1 className="text-3xl sm:text-4xl lg:text-[42px] font-extrabold text-white tracking-tight leading-[1.08]">
                    My Portfolio
                  </h1>
                  <p className="text-sm text-[#9ca3af] mt-2.5 max-w-xl leading-relaxed">
                    Curate your finest CAD models, photorealistic renders, and verified deliveries for <span className="text-white font-semibold">{displayName}</span>.
                  </p>
                </div>

                {/* Public URL copy bar */}
                {publicSlug && (
                  <div className="inline-flex items-center gap-2 max-w-full rounded-xl bg-[#0b0c0e]/70 border border-white/[0.07] px-3 py-2">
                    <span className="material-symbols-outlined text-[15px] text-[#2DD4BF] shrink-0">public</span>
                    <span className="text-[11px] font-medium text-[#9ca3af] truncate">
                      cadonce.com/portfolio/<strong className="text-white font-semibold">{publicSlug}</strong>
                    </span>
                    <button
                      type="button"
                      onClick={handleCopyProfileLink}
                      className="ml-1 shrink-0 px-2 py-0.5 rounded-md bg-white/[0.06] hover:bg-white/[0.12] text-[10px] font-bold text-[#F59E0B] transition-colors cursor-pointer"
                    >
                      Copy
                    </button>
                  </div>
                )}
              </div>

              <div className="relative z-10 flex flex-wrap items-center gap-3">
                <Link
                  href="/portfolio/new"
                  className="px-5 py-3 rounded-xl bg-gradient-to-r from-[#F59E0B] to-[#fbbf24] hover:brightness-110 text-[#0b0c0e] text-xs font-extrabold uppercase tracking-[0.08em] shadow-[0_8px_24px_rgba(245,158,11,0.25)] active:scale-[0.98] transition-all inline-flex items-center gap-2"
                >
                  <span className="material-symbols-outlined text-[18px]">add</span>
                  Add New Item
                </Link>

                <button
                  type="button"
                  onClick={handleCopyProfileLink}
                  className="px-5 py-3 rounded-xl bg-white/[0.05] hover:bg-white/[0.1] border border-white/[0.09] hover:border-white/20 text-white text-xs font-bold uppercase tracking-[0.08em] active:scale-[0.98] transition-all inline-flex items-center gap-2 cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[17px] text-[#F59E0B]">share</span>
                  Share Profile
                </button>

                {publicSlug && (
                  <Link
                    href={publicPath}
                    className="px-4 py-3 rounded-xl bg-transparent hover:bg-white/[0.05] border border-white/[0.07] text-[#c5cad3] hover:text-white text-xs font-bold tracking-wide transition-all inline-flex items-center gap-1.5"
                  >
                    <span>Preview Live</span>
                    <span className="material-symbols-outlined text-[15px]">open_in_new</span>
                  </Link>
                )}
              </div>
            </div>

            {/* 2x2 Real Stats Bento */}
            <div className="lg:col-span-4 grid grid-cols-2 gap-4">
              <div className="rounded-3xl bg-[#121419] border border-white/[0.07] hover:border-[#F59E0B]/30 p-5 sm:p-6 flex flex-col justify-between transition-colors relative overflow-hidden">
                <div className="w-9 h-9 rounded-xl bg-[#F59E0B]/10 border border-[#F59E0B]/20 flex items-center justify-center text-[#F59E0B]">
                  <span className="material-symbols-outlined text-[19px]">grid_view</span>
                </div>
                <div className="mt-4">
                  <p className="text-3xl sm:text-4xl font-extrabold text-white tracking-tight tabular-nums leading-none">
                    {portfolioItems.length}
                  </p>
                  <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#7c8291] mt-2">
                    Published Works
                  </p>
                </div>
              </div>

              <div className="rounded-3xl bg-[#121419] border border-white/[0.07] hover:border-[#2DD4BF]/30 p-5 sm:p-6 flex flex-col justify-between transition-colors relative overflow-hidden">
                <div className="w-9 h-9 rounded-xl bg-[#2DD4BF]/10 border border-[#2DD4BF]/20 flex items-center justify-center text-[#2DD4BF]">
                  <span className="material-symbols-outlined text-[19px]">view_in_ar</span>
                </div>
                <div className="mt-4">
                  <p className="text-3xl sm:text-4xl font-extrabold text-[#2DD4BF] tracking-tight tabular-nums leading-none">
                    {interactiveCount}
                  </p>
                  <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#7c8291] mt-2">
                    3D Interactive
                  </p>
                </div>
              </div>

              <div className="rounded-3xl bg-[#121419] border border-white/[0.07] hover:border-emerald-400/30 p-5 sm:p-6 flex flex-col justify-between transition-colors relative overflow-hidden">
                <div className="w-9 h-9 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-400">
                  <span className="material-symbols-outlined text-[19px]">task_alt</span>
                </div>
                <div className="mt-4">
                  <p className="text-3xl sm:text-4xl font-extrabold text-white tracking-tight tabular-nums leading-none">
                    {projects.length}
                  </p>
                  <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#7c8291] mt-2">
                    Completed Jobs
                  </p>
                </div>
              </div>

              <div className="rounded-3xl bg-[#121419] border border-white/[0.07] hover:border-white/20 p-5 sm:p-6 flex flex-col justify-between transition-colors relative overflow-hidden">
                <div className="w-9 h-9 rounded-xl bg-white/[0.05] border border-white/[0.08] flex items-center justify-center text-[#c5cad3]">
                  <span className="material-symbols-outlined text-[19px]">published_with_changes</span>
                </div>
                <div className="mt-4">
                  <p className="text-3xl sm:text-4xl font-extrabold text-white tracking-tight tabular-nums leading-none">
                    {totalRevisions}
                  </p>
                  <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#7c8291] mt-2">
                    Revisions Logged
                  </p>
                </div>
              </div>
            </div>
          </section>

          {/* Sticky Toolbar: Section Tabs, Search, Category Filter & View Mode */}
          <section className="sticky top-16 z-30 -mx-4 sm:-mx-6 lg:-mx-8 px-4 sm:px-6 lg:px-8 py-3 bg-[#0b0c0e]/85 backdrop-blur-xl border-y border-white/[0.06]">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
              {/* Section Switcher + Categories */}
              <div className="flex items-center gap-2 overflow-x-auto no-scrollbar pb-0.5 lg:pb-0">
                <div className="inline-flex items-center p-1 rounded-xl bg-[#14161b] border border-white/[0.07] shrink-0">
                  {(
                    [
                      { id: 'all', label: 'All' },
                      { id: 'work', label: `Work (${portfolioItems.length})` },
                      { id: 'history', label: `History (${projects.length})` },
                    ] as const
                  ).map((tab) => (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setSectionTab(tab.id)}
                      className={`px-3 py-1.5 rounded-lg text-[11px] font-bold transition-all cursor-pointer whitespace-nowrap ${
                        sectionTab === tab.id
                          ? 'bg-[#F59E0B] text-[#0b0c0e] shadow-sm'
                          : 'text-[#8b92a1] hover:text-white'
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>

                {showWork && categories.length > 1 && (
                  <div className="flex items-center gap-1.5 pl-1 border-l border-white/[0.08]">
                    <button
                      type="button"
                      onClick={() => setSelectedCategory('All')}
                      className={`shrink-0 px-3 py-1.5 rounded-full text-[11px] font-bold border transition-all cursor-pointer ${
                        selectedCategory === 'All'
                          ? 'bg-white text-[#0b0c0e] border-white'
                          : 'bg-[#14161b] text-[#9ca3af] border-white/[0.06] hover:text-white hover:border-white/15'
                      }`}
                    >
                      All Categories
                    </button>
                    {categories.map(([cat, count]) => (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setSelectedCategory(cat)}
                        className={`shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-bold border transition-all cursor-pointer ${
                          selectedCategory === cat
                            ? 'bg-white text-[#0b0c0e] border-white'
                            : 'bg-[#14161b] text-[#9ca3af] border-white/[0.06] hover:text-white hover:border-white/15'
                        }`}
                      >
                        <span>{cat}</span>
                        <span
                          className={`text-[9px] tabular-nums ${
                            selectedCategory === cat ? 'text-black/60' : 'text-[#6b7280]'
                          }`}
                        >
                          {count}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Search & Layout Toggle */}
              <div className="flex items-center gap-2 shrink-0">
                <div className="relative flex-1 sm:w-64">
                  <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-[17px] text-[#6b7280] pointer-events-none">
                    search
                  </span>
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search title, software, order #..."
                    className="w-full h-9 pl-9 pr-8 rounded-xl bg-[#14161b] border border-white/[0.07] text-xs text-white placeholder:text-[#6b7280] focus:outline-none focus:border-[#F59E0B]/60 focus:ring-1 focus:ring-[#F59E0B]/30 transition-all"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery('')}
                      aria-label="Clear search"
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#6b7280] hover:text-white cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[15px]">close</span>
                    </button>
                  )}
                </div>

                {showWork && (
                  <div className="flex items-center p-1 rounded-xl bg-[#14161b] border border-white/[0.07] gap-0.5">
                    {(
                      [
                        { id: 'grid', icon: 'grid_view', title: 'Gallery Grid' },
                        { id: 'compact', icon: 'view_comfy', title: 'Compact Grid' },
                        { id: 'list', icon: 'view_agenda', title: 'Detail List' },
                      ] as const
                    ).map((mode) => (
                      <button
                        key={mode.id}
                        type="button"
                        title={mode.title}
                        onClick={() => setViewMode(mode.id)}
                        className={`w-7 h-7 rounded-lg flex items-center justify-center transition-all cursor-pointer ${
                          viewMode === mode.id
                            ? 'bg-[#F59E0B]/15 text-[#F59E0B]'
                            : 'text-[#6b7280] hover:text-white hover:bg-white/[0.04]'
                        }`}
                      >
                        <span className="material-symbols-outlined text-[17px]">{mode.icon}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* Featured Work Section */}
          {showWork && (
            <section className="space-y-5">
              <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-2.5">
                  <span className="material-symbols-outlined text-[#F59E0B] text-[22px]">collections</span>
                  <h2 className="text-lg sm:text-xl font-bold text-white tracking-tight">Featured Work</h2>
                  <span className="px-2 py-0.5 rounded-full bg-white/[0.05] border border-white/[0.07] text-[10px] font-bold text-[#9ca3af] tabular-nums">
                    {filteredItems.length}
                  </span>
                </div>
                <Link
                  href="/portfolio/new"
                  className="text-xs font-bold text-[#F59E0B] hover:text-[#fbbf24] inline-flex items-center gap-1 transition-colors"
                >
                  <span className="material-symbols-outlined text-[16px]">add_circle</span>
                  Upload Render
                </Link>
              </div>

              {portfolioItems.length === 0 ? (
                <div className="rounded-3xl bg-[#121419] border border-dashed border-white/[0.1] p-12 sm:p-16 text-center space-y-4">
                  <div className="w-16 h-16 rounded-2xl bg-[#F59E0B]/10 border border-[#F59E0B]/20 flex items-center justify-center mx-auto">
                    <span className="material-symbols-outlined text-3xl text-[#F59E0B]">perm_media</span>
                  </div>
                  <div className="space-y-1">
                    <h3 className="text-lg font-bold text-white">Start building your showcase</h3>
                    <p className="text-xs text-[#8b92a1] max-w-md mx-auto leading-relaxed">
                      Upload high-resolution CAD renders and interactive 3D models so clients and organizations can inspect your craft.
                    </p>
                  </div>
                  <Link
                    href="/portfolio/new"
                    className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-xs font-extrabold uppercase tracking-[0.08em] shadow-[0_8px_24px_rgba(245,158,11,0.22)] transition-all"
                  >
                    <span className="material-symbols-outlined text-[17px]">add</span>
                    Add First Item
                  </Link>
                </div>
              ) : filteredItems.length === 0 ? (
                <div className="rounded-3xl bg-[#121419] border border-dashed border-white/[0.1] p-12 text-center space-y-3">
                  <span className="material-symbols-outlined text-3xl text-[#6b7280]">search_off</span>
                  <p className="text-sm font-bold text-white">No portfolio items match your filter</p>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedCategory('All');
                      setSearchQuery('');
                    }}
                    className="px-4 py-2 rounded-xl bg-white/[0.06] hover:bg-white/[0.12] border border-white/10 text-xs font-bold text-white transition-colors cursor-pointer"
                  >
                    Reset Filters
                  </button>
                </div>
              ) : viewMode !== 'list' ? (
                <div
                  className={
                    viewMode === 'compact'
                      ? 'grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4'
                      : 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5'
                  }
                >
                  {filteredItems.map(({ item, meta }) => {
                    const fallbackImg = getFallbackImage(item.id);
                    const coverImg = item.images?.[0] || fallbackImg;
                    const hasCad = Boolean(meta.cadFile);
                    const categoryLabel = meta.category || item.category || 'CAD Design';
                    const primarySoftware = meta.software ? meta.software.split(',')[0].trim() : '';
                    const swLogo = primarySoftware ? getSoftwareLogo(primarySoftware) : null;

                    return (
                      <article
                        key={item.id}
                        onClick={() => openModal(item, 'render')}
                        className="group relative flex flex-col rounded-2xl overflow-hidden bg-[#13151a] border border-white/[0.06] hover:border-[#F59E0B]/40 hover:bg-[#161920] transition-all duration-300 cursor-pointer shadow-[0_8px_28px_rgba(0,0,0,0.28)] hover:shadow-[0_18px_46px_rgba(0,0,0,0.5)] hover:-translate-y-0.5"
                      >
                        {/* Image Viewport */}
                        <div
                          className={`relative w-full overflow-hidden bg-[#0a0b0d] ${
                            viewMode === 'compact' ? 'aspect-square' : 'aspect-[4/3]'
                          }`}
                        >
                          <SafeImage
                            src={coverImg}
                            alt={item.title || 'Portfolio work'}
                            fallback={fallbackImg}
                            className="w-full h-full object-cover object-center group-hover:scale-[1.06] transition-transform duration-700"
                          />

                          <div className="pointer-events-none absolute inset-x-0 top-0 h-14 bg-gradient-to-b from-black/55 to-transparent" />
                          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-[#13151a]/90 via-[#13151a]/25 to-transparent" />

                          {/* Top Badges */}
                          <div className="absolute top-3 left-3 z-10 flex items-center gap-1.5">
                            {hasCad && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#0b0c0e]/85 backdrop-blur-md border border-[#2DD4BF]/35 text-[9px] font-bold uppercase tracking-[0.12em] text-[#2DD4BF]">
                                <span className="material-symbols-outlined text-[12px]">deployed_code</span>
                                3D
                              </span>
                            )}
                            {item.images && item.images.length > 1 && (
                              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-[#0b0c0e]/80 backdrop-blur-md border border-white/10 text-[9px] font-bold text-white/85 tabular-nums">
                                <span className="material-symbols-outlined text-[11px]">photo_library</span>
                                {item.images.length}
                              </span>
                            )}
                          </div>

                          {/* Top-Right Price Badge (if present) */}
                          {meta.price !== null && (
                            <span className="absolute top-3 right-3 z-10 px-2 py-0.5 rounded-md bg-[#0b0c0e]/85 backdrop-blur-md border border-[#F59E0B]/35 text-[10px] font-extrabold text-[#F59E0B] tabular-nums">
                              ${meta.price.toLocaleString()}
                            </span>
                          )}

                          {/* Hover Quick Actions */}
                          <div className="absolute inset-x-3 bottom-3 z-10 flex items-center justify-between gap-2 opacity-0 translate-y-1.5 group-hover:opacity-100 group-hover:translate-y-0 transition-all duration-200">
                            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0b0c0e]/85 backdrop-blur-md border border-white/15 text-[10px] font-bold text-white">
                              <span className="material-symbols-outlined text-[13px] text-[#F59E0B]">visibility</span>
                              Preview
                            </span>
                            {hasCad && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  openModal(item, '3d');
                                }}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#2DD4BF] text-[#0b0c0e] text-[10px] font-extrabold hover:brightness-110 transition-all cursor-pointer"
                              >
                                <span className="material-symbols-outlined text-[13px]">3d_rotation</span>
                                3D
                              </button>
                            )}
                          </div>
                        </div>

                        {/* Card Info */}
                        <div className={`flex flex-col flex-1 justify-between ${viewMode === 'compact' ? 'p-3 gap-2' : 'p-4 gap-3'}`}>
                          <div className="space-y-1.5 min-w-0">
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#2DD4BF]/90 truncate">
                                {categoryLabel}
                              </span>
                              {primarySoftware && viewMode !== 'compact' && (
                                <span className="inline-flex items-center gap-1 text-[10px] font-medium text-[#7c8291] shrink-0">
                                  {swLogo && <img src={swLogo} alt={primarySoftware} className="w-3 h-3 rounded-sm object-contain" />}
                                  <span className="max-w-[78px] truncate">{primarySoftware}</span>
                                </span>
                              )}
                            </div>

                            <h3 className="text-[14px] sm:text-[15px] font-bold text-white leading-snug line-clamp-1 group-hover:text-[#F59E0B] transition-colors">
                              {item.title || 'Untitled Design'}
                            </h3>

                            {viewMode !== 'compact' && meta.narrative && (
                              <p className="text-[12px] text-[#8b92a1] line-clamp-2 leading-relaxed">
                                {meta.narrative}
                              </p>
                            )}
                          </div>

                          {/* Card Footer Actions (always accessible on touch devices) */}
                          <div className="flex items-center justify-between gap-2 pt-3 border-t border-white/[0.06]">
                            <span className="text-[10px] font-medium text-[#6b7280] truncate">
                              {formatDate(item.created_at || item.createdAt)}
                            </span>

                            <div className="flex items-center gap-1.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                              <button
                                type="button"
                                onClick={() => handleCopyItemLink(item)}
                                title="Copy share link"
                                className="w-7 h-7 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] border border-white/[0.07] text-[#9ca3af] hover:text-white flex items-center justify-center transition-colors cursor-pointer"
                              >
                                <span className="material-symbols-outlined text-[14px]">link</span>
                              </button>
                              <Link
                                href={`/portfolio/edit/${item.id}`}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#F59E0B]/12 hover:bg-[#F59E0B] border border-[#F59E0B]/25 hover:border-[#F59E0B] text-[#F59E0B] hover:text-[#0b0c0e] text-[10px] font-extrabold transition-all"
                              >
                                <span className="material-symbols-outlined text-[13px]">edit</span>
                                Edit
                              </Link>
                            </div>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              ) : (
                /* List / Detail View */
                <div className="space-y-3">
                  {filteredItems.map(({ item, meta }) => {
                    const fallbackImg = getFallbackImage(item.id);
                    const coverImg = item.images?.[0] || fallbackImg;
                    const hasCad = Boolean(meta.cadFile);
                    const categoryLabel = meta.category || item.category || 'CAD Design';
                    const softwareList = meta.software
                      ? meta.software
                          .split(',')
                          .map((s) => s.trim())
                          .filter(Boolean)
                      : [];

                    return (
                      <article
                        key={item.id}
                        onClick={() => openModal(item, 'render')}
                        className="group flex flex-col sm:flex-row gap-4 sm:gap-5 p-3 sm:p-4 rounded-2xl bg-[#13151a] border border-white/[0.06] hover:border-[#F59E0B]/35 hover:bg-[#161920] transition-all cursor-pointer"
                      >
                        <div className="relative w-full sm:w-52 aspect-[16/10] sm:aspect-[4/3] rounded-xl overflow-hidden bg-[#0a0b0d] shrink-0">
                          <SafeImage
                            src={coverImg}
                            alt={item.title || 'Portfolio item'}
                            fallback={fallbackImg}
                            className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                          />
                          {hasCad && (
                            <span className="absolute top-2.5 left-2.5 inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#0b0c0e]/85 backdrop-blur-md border border-[#2DD4BF]/35 text-[9px] font-bold uppercase tracking-[0.12em] text-[#2DD4BF]">
                              <span className="material-symbols-outlined text-[12px]">deployed_code</span>
                              3D
                            </span>
                          )}
                        </div>

                        <div className="flex-1 min-w-0 flex flex-col justify-between gap-3 py-0.5">
                          <div className="space-y-1.5">
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0">
                                <span className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#2DD4BF]">
                                  {categoryLabel}
                                </span>
                                <h3 className="text-base sm:text-lg font-bold text-white group-hover:text-[#F59E0B] transition-colors truncate mt-0.5">
                                  {item.title || 'Untitled Design'}
                                </h3>
                              </div>
                              {meta.price !== null && (
                                <span className="shrink-0 px-2.5 py-1 rounded-lg bg-[#F59E0B]/12 border border-[#F59E0B]/25 text-xs font-extrabold text-[#F59E0B] tabular-nums">
                                  ${meta.price.toLocaleString()}
                                </span>
                              )}
                            </div>

                            <p className="text-xs text-[#8b92a1] line-clamp-2 leading-relaxed">
                              {meta.narrative || 'No additional description added yet.'}
                            </p>

                            {softwareList.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                {softwareList.map((sw) => {
                                  const logo = getSoftwareLogo(sw);
                                  return (
                                    <span
                                      key={sw}
                                      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.06] text-[10px] font-semibold text-[#c5cad3]"
                                    >
                                      {logo && <img src={logo} alt={sw} className="w-3 h-3 rounded-sm object-contain" />}
                                      {sw}
                                    </span>
                                  );
                                })}
                              </div>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-white/[0.06]">
                            <span className="text-[11px] font-medium text-[#6b7280]">
                              Published {formatDate(item.created_at || item.createdAt)}
                            </span>

                            <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                              <button
                                type="button"
                                onClick={() => handleCopyItemLink(item)}
                                className="px-3 py-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] border border-white/[0.07] text-[#c5cad3] hover:text-white text-[11px] font-bold transition-colors cursor-pointer inline-flex items-center gap-1"
                              >
                                <span className="material-symbols-outlined text-[14px]">link</span>
                                Copy Link
                              </button>
                              <Link
                                href={`/portfolio/edit/${item.id}`}
                                className="px-3 py-1.5 rounded-lg bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-[11px] font-extrabold transition-colors inline-flex items-center gap-1"
                              >
                                <span className="material-symbols-outlined text-[14px]">edit</span>
                                Edit
                              </Link>
                            </div>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Platform History Section */}
          {showHistory && (
            <section className="space-y-5 pt-2">
              <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-2.5">
                  <span className="material-symbols-outlined text-[#2DD4BF] text-[22px]">history</span>
                  <h2 className="text-lg sm:text-xl font-bold text-white tracking-tight">Platform History</h2>
                  <span className="px-2 py-0.5 rounded-full bg-white/[0.05] border border-white/[0.07] text-[10px] font-bold text-[#9ca3af] tabular-nums">
                    {filteredProjects.length}
                  </span>
                </div>
                <Link
                  href="/projects"
                  className="text-xs font-bold text-[#2DD4BF] hover:brightness-110 inline-flex items-center gap-1 transition-all"
                >
                  All Projects
                  <span className="material-symbols-outlined text-[15px]">arrow_forward</span>
                </Link>
              </div>

              {filteredProjects.length === 0 ? (
                <div className="rounded-3xl bg-[#121419] border border-dashed border-white/[0.1] p-12 text-center space-y-2">
                  <span className="material-symbols-outlined text-3xl text-[#6b7280]">history_toggle_off</span>
                  <p className="text-sm font-bold text-white">No completed platform projects yet</p>
                  <p className="text-xs text-[#8b92a1]">
                    Completed and approved orders delivered through CADOnce will appear automatically in your verified timeline.
                  </p>
                </div>
              ) : (
                <div className="relative pl-6 sm:pl-9 border-l border-white/[0.1] space-y-4 ml-2 sm:ml-3">
                  {filteredProjects.map((project) => {
                    const thumb = getFirstProjectImage(project.images);
                    const fallbackImg = getFallbackImage(project.id);
                    const revCount = Array.isArray(project.revisions) ? project.revisions.length : 0;

                    return (
                      <div key={project.id} className="relative group">
                        {/* Timeline Node */}
                        <span className="absolute -left-[29px] sm:-left-[41px] top-1/2 -translate-y-1/2 w-2.5 h-2.5 rounded-full bg-[#1e222a] border-2 border-[#0b0c0e] ring-1 ring-white/20 group-hover:bg-[#2DD4BF] group-hover:ring-[#2DD4BF]/50 transition-all" />

                        <div className="rounded-2xl bg-[#13151a] border border-white/[0.06] hover:border-[#2DD4BF]/35 hover:bg-[#161920] p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 transition-all">
                          <div className="flex items-center gap-4 min-w-0">
                            <div className="relative w-16 h-16 sm:w-20 sm:h-20 rounded-xl bg-[#0a0b0d] border border-white/[0.07] overflow-hidden shrink-0">
                              <SafeImage
                                src={thumb}
                                alt={project.title || 'Project'}
                                fallback={fallbackImg}
                                className="w-full h-full object-cover"
                              />
                            </div>

                            <div className="min-w-0 space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/12 border border-emerald-500/25 text-[9px] font-bold uppercase tracking-[0.12em] text-emerald-400">
                                  <span className="material-symbols-outlined text-[12px]">check_circle</span>
                                  Delivered
                                </span>
                                {project.orderId && (
                                  <span className="text-[10px] font-mono font-bold text-[#7c8291]">
                                    #{project.orderId}
                                  </span>
                                )}
                              </div>

                              <h3 className="text-sm sm:text-base font-bold text-white truncate group-hover:text-[#F59E0B] transition-colors">
                                {project.title || 'Completed CAD Order'}
                              </h3>

                              <p className="text-[11px] text-[#7c8291] truncate">
                                {project.client ? `Client: ${project.client} • ` : ''}
                                {formatDate(project.updated_at || project.date || project.created_at)}
                              </p>
                            </div>
                          </div>

                          <div className="flex items-center justify-between sm:justify-end gap-2.5 pt-3 sm:pt-0 border-t sm:border-t-0 border-white/[0.06] shrink-0">
                            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.04] border border-white/[0.07] text-[10px] font-bold text-[#c5cad3] tabular-nums">
                              <span className="material-symbols-outlined text-[14px] text-[#2DD4BF]">
                                published_with_changes
                              </span>
                              {revCount} {revCount === 1 ? 'Revision' : 'Revisions'}
                            </span>

                            <Link
                              href={`/projects/${encodeURIComponent(project.id)}`}
                              className="px-3 py-1.5 rounded-lg bg-white/[0.05] hover:bg-[#F59E0B] border border-white/[0.08] hover:border-[#F59E0B] text-white hover:text-[#0b0c0e] text-[11px] font-bold transition-all inline-flex items-center gap-1"
                            >
                              Open
                              <span className="material-symbols-outlined text-[14px]">arrow_forward</span>
                            </Link>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}
        </div>

        {/* Portfolio Item Quick Preview Modal */}
        {selectedItem &&
          (() => {
            const meta = parseDescription(selectedItem.description, selectedItem.price);
            const fallbackImg = getFallbackImage(selectedItem.id);
            const imagesList = selectedItem.images?.length ? selectedItem.images : [fallbackImg];
            const hasCad = Boolean(meta.cadFile);
            const softwareList = meta.software
              ? meta.software
                  .split(',')
                  .map((s) => s.trim())
                  .filter(Boolean)
              : [];

            return (
              <div className="fixed inset-0 z-[500] flex items-center justify-center p-3 sm:p-6">
                <div
                  className="absolute inset-0 bg-black/85 backdrop-blur-md animate-in fade-in duration-200"
                  onClick={closeModal}
                />

                <div className="relative w-full max-w-6xl max-h-[90vh] bg-[#111318] border border-white/[0.1] rounded-3xl overflow-hidden shadow-[0_32px_100px_rgba(0,0,0,0.8)] flex flex-col lg:flex-row animate-in fade-in zoom-in-95 duration-200">
                  <button
                    type="button"
                    onClick={closeModal}
                    aria-label="Close preview"
                    className="absolute top-4 right-4 z-50 w-9 h-9 rounded-full bg-[#0b0c0e]/80 backdrop-blur-md border border-white/15 text-white/80 hover:text-white hover:border-white/40 flex items-center justify-center transition-all cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[20px]">close</span>
                  </button>

                  {/* Left Media Stage */}
                  <div className="flex-1 bg-[#07080a] relative flex flex-col min-h-[300px] sm:min-h-[420px] lg:min-h-[560px] lg:border-r border-white/[0.07]">
                    {hasCad && (
                      <div className="absolute top-4 left-4 z-30 inline-flex items-center p-1 rounded-full bg-[#0b0c0e]/85 backdrop-blur-md border border-white/10 gap-1">
                        <button
                          type="button"
                          onClick={() => setActiveMediaTab('render')}
                          className={`px-3.5 py-1.5 rounded-full text-[10px] font-bold uppercase tracking-wider flex items-center gap-1.5 transition-all cursor-pointer ${
                            activeMediaTab === 'render'
                              ? 'bg-[#F59E0B] text-[#0b0c0e]'
                              : 'text-[#9ca3af] hover:text-white'
                          }`}
                        >
                          <span className="material-symbols-outlined text-[14px]">photo_library</span>
                          Renders
                        </button>
                        <button
                          type="button"
                          onClick={() => setActiveMediaTab('3d')}
                          className={`px-3.5 py-1.5 rounded-full text-[10px] font-bold uppercase tracking-wider flex items-center gap-1.5 transition-all cursor-pointer ${
                            activeMediaTab === '3d'
                              ? 'bg-[#2DD4BF] text-[#0b0c0e]'
                              : 'text-[#9ca3af] hover:text-white'
                          }`}
                        >
                          <span className="material-symbols-outlined text-[14px]">view_in_ar</span>
                          3D Viewport
                        </button>
                      </div>
                    )}

                    <div className="flex-1 relative flex items-center justify-center overflow-hidden p-4 sm:p-6">
                      {activeMediaTab === '3d' && hasCad ? (
                        <div className="w-full h-full min-h-[340px] pt-10">
                          <ViewportCanvas fileUrl={meta.cadFile} metalType="gold" isAutoRotate={true} />
                        </div>
                      ) : (
                        <>
                          <SafeImage
                            src={imagesList[activeImageIdx] || fallbackImg}
                            alt={selectedItem.title || 'Portfolio preview'}
                            fallback={fallbackImg}
                            className="max-w-full max-h-[58vh] lg:max-h-[68vh] object-contain rounded-xl"
                          />

                          {imagesList.length > 1 && (
                            <>
                              <button
                                type="button"
                                onClick={() =>
                                  setActiveImageIdx((prev) => (prev - 1 + imagesList.length) % imagesList.length)
                                }
                                aria-label="Previous image"
                                className="absolute left-4 top-1/2 -translate-y-1/2 w-10 h-10 rounded-full bg-[#0b0c0e]/75 backdrop-blur-md border border-white/15 text-white hover:border-[#F59E0B] flex items-center justify-center transition-colors cursor-pointer"
                              >
                                <span className="material-symbols-outlined text-[20px]">chevron_left</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => setActiveImageIdx((prev) => (prev + 1) % imagesList.length)}
                                aria-label="Next image"
                                className="absolute right-4 top-1/2 -translate-y-1/2 w-10 h-10 rounded-full bg-[#0b0c0e]/75 backdrop-blur-md border border-white/15 text-white hover:border-[#F59E0B] flex items-center justify-center transition-colors cursor-pointer"
                              >
                                <span className="material-symbols-outlined text-[20px]">chevron_right</span>
                              </button>
                            </>
                          )}
                        </>
                      )}
                    </div>

                    {activeMediaTab === 'render' && imagesList.length > 1 && (
                      <div className="px-4 py-3 border-t border-white/[0.06] bg-[#0b0c0e]/80 flex items-center gap-2 overflow-x-auto no-scrollbar">
                        {imagesList.map((imgUrl, idx) => (
                          <button
                            key={`${imgUrl}-${idx}`}
                            type="button"
                            onClick={() => setActiveImageIdx(idx)}
                            className={`w-14 h-14 rounded-lg overflow-hidden shrink-0 border-2 transition-all cursor-pointer ${
                              idx === activeImageIdx
                                ? 'border-[#F59E0B] opacity-100'
                                : 'border-transparent opacity-55 hover:opacity-90'
                            }`}
                          >
                            <img src={imgUrl} alt={`Render ${idx + 1}`} className="w-full h-full object-cover" />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Right Details Panel */}
                  <div className="w-full lg:w-[360px] shrink-0 bg-[#12141a] p-6 sm:p-7 overflow-y-auto flex flex-col justify-between gap-6">
                    <div className="space-y-5">
                      <div className="space-y-2 pr-8">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="px-2.5 py-0.5 rounded-md bg-[#2DD4BF]/12 border border-[#2DD4BF]/25 text-[10px] font-bold uppercase tracking-[0.14em] text-[#2DD4BF]">
                            {meta.category || selectedItem.category || 'CAD Design'}
                          </span>
                          {meta.price !== null && (
                            <span className="px-2.5 py-0.5 rounded-md bg-[#F59E0B]/15 border border-[#F59E0B]/30 text-[10px] font-extrabold text-[#F59E0B] tabular-nums">
                              ${meta.price.toLocaleString()}
                            </span>
                          )}
                        </div>
                        <h2 className="text-xl sm:text-2xl font-extrabold text-white tracking-tight leading-snug">
                          {selectedItem.title || 'Untitled Design'}
                        </h2>
                        <p className="text-[11px] font-medium text-[#6b7280]">
                          Added {formatDate(selectedItem.created_at || selectedItem.createdAt)}
                        </p>
                      </div>

                      {softwareList.length > 0 && (
                        <div className="space-y-2">
                          <h4 className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#6b7280]">
                            Software Used
                          </h4>
                          <div className="flex flex-wrap gap-2">
                            {softwareList.map((sw) => {
                              const logo = getSoftwareLogo(sw);
                              return (
                                <span
                                  key={sw}
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/[0.04] border border-white/[0.07] text-[11px] font-semibold text-white/90"
                                >
                                  {logo && <img src={logo} alt={sw} className="w-3.5 h-3.5 rounded-sm object-contain" />}
                                  {sw}
                                </span>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      <div className="space-y-2">
                        <h4 className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#6b7280]">
                          Project Notes
                        </h4>
                        <p className="text-xs text-[#b5bbc7] leading-relaxed whitespace-pre-wrap">
                          {meta.narrative || 'No additional notes added for this piece.'}
                        </p>
                      </div>
                    </div>

                    <div className="pt-4 border-t border-white/[0.07] flex flex-col gap-2.5">
                      <Link
                        href={`/portfolio/edit/${selectedItem.id}`}
                        className="w-full py-2.5 rounded-xl bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-xs font-extrabold tracking-wide flex items-center justify-center gap-1.5 transition-colors"
                      >
                        <span className="material-symbols-outlined text-[16px]">edit</span>
                        Edit Portfolio Item
                      </Link>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleCopyItemLink(selectedItem)}
                          className="flex-1 py-2.5 rounded-xl bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-white text-[11px] font-bold flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                        >
                          <span className="material-symbols-outlined text-[15px]">share</span>
                          Share Link
                        </button>
                        {publicSlug && (
                          <Link
                            href={`${publicPath}/${encodeURIComponent(selectedItem.id)}`}
                            className="flex-1 py-2.5 rounded-xl bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-white text-[11px] font-bold flex items-center justify-center gap-1.5 transition-colors"
                          >
                            <span className="material-symbols-outlined text-[15px]">open_in_new</span>
                            Public View
                          </Link>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })()}
      </div>
    </AuthGuard>
  );
}
