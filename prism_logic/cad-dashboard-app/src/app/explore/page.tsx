"use client";

import React, { useEffect, useState, useMemo, useCallback } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useAuth } from '@/components/AuthProvider';
import { getExploreItems } from '@/app/actions';

const ViewportCanvas = dynamic(() => import('@/components/viewport/ViewportCanvas'), {
  ssr: false,
  loading: () => (
    <div className="w-full h-full min-h-[360px] flex items-center justify-center bg-[#0a0b0d] text-[#F59E0B] rounded-2xl">
      <div className="flex flex-col items-center gap-3">
        <div className="w-9 h-9 border-2 border-[#F59E0B] border-t-transparent rounded-full animate-spin" />
        <p className="text-[10px] font-bold tracking-[0.2em] uppercase text-white/60">
          Initializing 3D Viewport
        </p>
      </div>
    </div>
  ),
});

interface DesignerInfo {
  fullName?: string;
  avatarUrl?: string | null;
  specialty?: string;
  email?: string;
}

interface ExploreItem {
  id: string;
  designer_id?: string;
  title?: string;
  description?: string;
  category?: string;
  price?: number | string | null;
  images?: string[];
  created_at?: string;
  createdAt?: string;
  designer?: DesignerInfo;
}

interface ParsedMeta {
  category: string;
  software: string;
  cadFile: string;
  price: number | null;
  narrative: string;
}

interface SpotlightSlide {
  id: string;
  badge: string;
  tolerance: string;
  category: string;
  title: string;
  subtitle: string;
  software: string[];
  image: string;
  secondaryTag: string;
  stats: { label: string; value: string; accent?: 'amber' | 'cyan' | 'white' }[];
  studioHref: string;
  secondaryHref: string;
  secondaryLabel: string;
}

const SPOTLIGHT_SLIDES: SpotlightSlide[] = [
  {
    id: 'spotlight-celestial',
    badge: 'Staff Pick',
    tolerance: '±0.008 mm',
    category: 'Jewellery CAD',
    title: 'Chrono-Pavé Celestial Halo Ring',
    subtitle:
      'High-precision split-shank halo engineering with double-tier micro-prongs, calibrated stone seats, and CNC-ready under-gallery topology.',
    software: ['Rhino 7', 'MatrixGold'],
    image: '/jewelry_clean.png',
    secondaryTag: 'Topology Split View',
    stats: [
      { label: 'Formats', value: '3DM · STL', accent: 'white' },
      { label: 'Tolerance', value: '±0.008mm', accent: 'cyan' },
      { label: 'Workflow', value: 'Wax & CNC', accent: 'amber' },
    ],
    studioHref: '/render',
    secondaryHref: '/portfolio',
    secondaryLabel: 'My Portfolio',
  },
  {
    id: 'spotlight-filigree',
    badge: 'Featured Render',
    tolerance: '±0.010 mm',
    category: 'Haute Jewellery',
    title: 'Dual-Tone Filigree Solitaire Master',
    subtitle:
      'Photorealistic KeyShot showcase combining hand-sculpted yellow gold scroll filigree with micro-pavé platinum cathedral shoulders.',
    software: ['MatrixGold', 'KeyShot'],
    image: '/jewelry_cad_masterpiece.png',
    secondaryTag: 'Ray-Traced Master',
    stats: [
      { label: 'Metal', value: '18K · PT950', accent: 'white' },
      { label: 'Setting', value: 'Micro-Pavé', accent: 'amber' },
      { label: 'Finish', value: '4K Studio', accent: 'cyan' },
    ],
    studioHref: '/render',
    secondaryHref: '/portfolio/new',
    secondaryLabel: 'Publish Work',
  },
  {
    id: 'spotlight-actuator',
    badge: 'Engineering Pick',
    tolerance: '±0.005 mm',
    category: 'Industrial CAD',
    title: 'Unit-L79 Multi-Axis Servo Actuator',
    subtitle:
      'Full hard-surface mechanical assembly featuring helical gear train tolerances, braided hydraulic lines, and anodized housing mounts.',
    software: ['SolidWorks', 'Blender'],
    image: '/mechanical_cad_masterpiece.png',
    secondaryTag: 'Hard-Surface Assembly',
    stats: [
      { label: 'Formats', value: 'STEP · OBJ', accent: 'white' },
      { label: 'Precision', value: '±0.005mm', accent: 'cyan' },
      { label: 'Assembly', value: '142 Parts', accent: 'amber' },
    ],
    studioHref: '/render',
    secondaryHref: '/portfolio',
    secondaryLabel: 'My Portfolio',
  },
];

const SOFTWARE_LOGOS: { match: string; logo: string; label: string }[] = [
  { match: 'rhino', logo: '/rhino-logo.png', label: 'Rhino' },
  { match: 'matrix', logo: '/matrixgold-logo.png', label: 'MatrixGold' },
  { match: 'solidworks', logo: '/solidworks-logo.png', label: 'SolidWorks' },
  { match: 'blender', logo: '/blender-logo.png', label: 'Blender' },
  { match: 'zbrush', logo: '/zbrush-logo.jpg', label: 'ZBrush' },
  { match: 'keyshot', logo: '/keyshot-logo.jpg', label: 'KeyShot' },
  { match: 'jewelcad', logo: '/jewelcad-logo.webp', label: 'JewelCAD' },
];

const FALLBACK_IMAGES = [
  '/jewelry_cad_masterpiece.png',
  '/jewelry_clean.png',
  '/mechanical_cad_masterpiece.png',
];

const CATEGORY_TABS = [
  { id: 'All', label: 'All 3D & CAD', icon: 'apps' },
  { id: 'Jewellery', label: 'Jewellery', icon: 'diamond' },
  { id: 'Industrial', label: 'Industrial', icon: 'precision_manufacturing' },
  { id: 'Renders', label: 'Renders', icon: 'photo_camera' },
  { id: 'Sculpting', label: 'Sculpting', icon: 'brush' },
  { id: '3D Viewable', label: '3D Viewable', icon: 'view_in_ar' },
] as const;

type CategoryId = (typeof CATEGORY_TABS)[number]['id'];
type SortMode = 'newest' | 'title' | 'interactive' | 'price';
type ViewMode = 'grid' | 'compact' | 'list';

function getSoftwareLogo(name: string): string | null {
  const lower = name.toLowerCase();
  const found = SOFTWARE_LOGOS.find((s) => lower.includes(s.match));
  return found ? found.logo : null;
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

  let narrative = descStr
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

function getFallbackImage(seed: string | number): string {
  const str = String(seed || '0');
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = (hash * 31 + str.charCodeAt(i)) % FALLBACK_IMAGES.length;
  }
  return FALLBACK_IMAGES[Math.abs(hash) % FALLBACK_IMAGES.length];
}

function formatDate(dateStr?: string): string {
  if (!dateStr) return 'Recently published';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return 'Recently published';
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function matchesCategory(item: ExploreItem, parsed: ParsedMeta, activeCat: CategoryId): boolean {
  if (activeCat === 'All') return true;
  if (activeCat === '3D Viewable') return Boolean(parsed.cadFile);

  const haystack = `${parsed.category} ${item.category || ''} ${item.title || ''} ${parsed.narrative} ${parsed.software}`.toLowerCase();
  if (activeCat === 'Jewellery') {
    return /jewel|ring|emerald|diamond|pendant|necklace|bracelet|bangle|earring|solitaire|pav|halo|prong|matrixgold|jewelcad/.test(
      haystack
    );
  }
  if (activeCat === 'Industrial') {
    return /industrial|mechanical|gear|engine|actuator|solidworks|parametric|assembly|turbine|drone|automotive|valve|cnc/.test(
      haystack
    );
  }
  if (activeCat === 'Renders') {
    return /render|keyshot|ray|photoreal|visual|studio|lighting|blender/.test(haystack);
  }
  if (activeCat === 'Sculpting') {
    return /sculpt|zbrush|character|organic|bust|relief|clay|figurine/.test(haystack);
  }
  return true;
}

function ExploreImage({
  src,
  alt,
  fallback,
  className = '',
}: {
  src?: string;
  alt: string;
  fallback: string;
  className?: string;
}) {
  const [imgSrc, setImgSrc] = useState(src || fallback);
  const [loaded, setLoaded] = useState(false);
  const imgRef = React.useRef<HTMLImageElement | null>(null);

  useEffect(() => {
    setImgSrc(src || fallback);
    if (imgRef.current?.complete && imgRef.current?.naturalWidth > 0 && imgRef.current.currentSrc.endsWith(src || fallback)) {
      setLoaded(true);
    } else {
      setLoaded(false);
    }
  }, [src, fallback]);

  return (
    <>
      {!loaded && <div className="absolute inset-0 bg-[#111317] skeleton-shimmer" />}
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

export default function ExplorePage() {
  const { isAuthenticated } = useAuth();

  const [items, setItems] = useState<ExploreItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Hero carousel
  const [activeSlideIdx, setActiveSlideIdx] = useState(0);
  const [isSlidePaused, setIsSlidePaused] = useState(false);

  // Filters & view state
  const [selectedCategory, setSelectedCategory] = useState<CategoryId>('All');
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState<SortMode>('newest');
  const [viewMode, setViewMode] = useState<ViewMode>('grid');
  const [savedIds, setSavedIds] = useState<string[]>([]);
  const [showSavedOnly, setShowSavedOnly] = useState(false);

  // Modal state
  const [selectedItem, setSelectedItem] = useState<ExploreItem | null>(null);
  const [activeMediaTab, setActiveMediaTab] = useState<'render' | '3d'>('render');
  const [activeImageIdx, setActiveImageIdx] = useState(0);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 2800);
  }, []);

  // Load saved bookmarks from localStorage
  useEffect(() => {
    try {
      const raw = localStorage.getItem('cadonce_explore_saved');
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) setSavedIds(parsed);
      }
    } catch {
      // ignore storage errors
    }
  }, []);

  // Fetch real Explore items
  useEffect(() => {
    let active = true;
    const fetchItems = async () => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const res = await getExploreItems();
        if (!active) return;
        if (res.success && Array.isArray(res.data)) {
          setItems(res.data);
        } else {
          setErrorMsg(res.error || 'Unable to load community creations right now.');
        }
      } catch (err: any) {
        if (!active) return;
        setErrorMsg(err?.message || 'Unable to load community creations right now.');
      } finally {
        if (active) setLoading(false);
      }
    };
    fetchItems();
    return () => {
      active = false;
    };
  }, []);

  // Auto-advance hero spotlight
  useEffect(() => {
    if (isSlidePaused) return;
    const timer = setInterval(() => {
      setActiveSlideIdx((prev) => (prev + 1) % SPOTLIGHT_SLIDES.length);
    }, 7000);
    return () => clearInterval(timer);
  }, [isSlidePaused]);

  const toggleSave = useCallback(
    (e: React.MouseEvent | null, id: string) => {
      if (e) e.stopPropagation();
      setSavedIds((prev) => {
        const exists = prev.includes(id);
        const next = exists ? prev.filter((item) => item !== id) : [...prev, id];
        try {
          localStorage.setItem('cadonce_explore_saved', JSON.stringify(next));
        } catch {
          // ignore
        }
        showToast(exists ? 'Removed from saved creations' : 'Saved to your collection');
        return next;
      });
    },
    [showToast]
  );

  // Enrich items once with parsed metadata
  const enrichedItems = useMemo(() => {
    return items.map((item) => ({
      item,
      meta: parseDescription(item.description, item.price),
    }));
  }, [items]);

  // Unique real creators derived from portfolio items
  const creators = useMemo(() => {
    const map = new Map<
      string,
      { id: string; hasPortfolioId: boolean; name: string; avatarUrl: string | null; specialty: string; count: number; email?: string }
    >();
    enrichedItems.forEach(({ item }) => {
      const hasPortfolioId = Boolean(item.designer_id);
      const id = item.designer_id || item.designer?.email || item.designer?.fullName || 'anon';
      const existing = map.get(id);
      if (existing) {
        existing.count += 1;
      } else {
        map.set(id, {
          id,
          hasPortfolioId,
          name: item.designer?.fullName || 'CAD Creator',
          avatarUrl: item.designer?.avatarUrl || null,
          specialty: item.designer?.specialty || '3D CAD Designer',
          count: 1,
          email: item.designer?.email,
        });
      }
    });
    return Array.from(map.values())
      .sort((a, b) => b.count - a.count)
      .slice(0, 6);
  }, [enrichedItems]);

  // Category counts
  const categoryCounts = useMemo(() => {
    const counts: Record<CategoryId, number> = {
      All: enrichedItems.length,
      Jewellery: 0,
      Industrial: 0,
      Renders: 0,
      Sculpting: 0,
      '3D Viewable': 0,
    };
    enrichedItems.forEach(({ item, meta }) => {
      CATEGORY_TABS.forEach((tab) => {
        if (tab.id !== 'All' && matchesCategory(item, meta, tab.id)) {
          counts[tab.id] += 1;
        }
      });
    });
    return counts;
  }, [enrichedItems]);

  // Filtered and sorted list
  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = enrichedItems.filter(({ item, meta }) => {
      if (showSavedOnly && !savedIds.includes(item.id)) return false;
      if (!matchesCategory(item, meta, selectedCategory)) return false;
      if (!q) return true;
      const hay = [
        item.title,
        item.category,
        meta.category,
        meta.software,
        meta.narrative,
        item.designer?.fullName,
        item.designer?.specialty,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });

    const sorted = [...list];
    if (sortBy === 'title') {
      sorted.sort((a, b) => (a.item.title || '').localeCompare(b.item.title || ''));
    } else if (sortBy === 'interactive') {
      sorted.sort((a, b) => Number(Boolean(b.meta.cadFile)) - Number(Boolean(a.meta.cadFile)));
    } else if (sortBy === 'price') {
      sorted.sort((a, b) => (b.meta.price ?? -1) - (a.meta.price ?? -1));
    } else {
      sorted.sort((a, b) => {
        const tA = new Date(a.item.created_at || a.item.createdAt || 0).getTime();
        const tB = new Date(b.item.created_at || b.item.createdAt || 0).getTime();
        return tB - tA;
      });
    }
    return sorted;
  }, [enrichedItems, selectedCategory, searchQuery, sortBy, showSavedOnly, savedIds]);

  const activeSlide = SPOTLIGHT_SLIDES[activeSlideIdx];
  const interactiveCount = categoryCounts['3D Viewable'];

  const openModal = useCallback((item: ExploreItem, initialTab: 'render' | '3d' = 'render') => {
    setSelectedItem(item);
    setActiveImageIdx(0);
    setActiveMediaTab(initialTab);
  }, []);

  const closeModal = useCallback(() => {
    setSelectedItem(null);
  }, []);

  // Keyboard navigation for modal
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

  const resetFilters = () => {
    setSelectedCategory('All');
    setSearchQuery('');
    setShowSavedOnly(false);
    setSortBy('newest');
  };

  const handleShareItem = async (item: ExploreItem) => {
    const shareUrl = item.designer_id
      ? `${window.location.origin}/portfolio/${item.designer_id}/${item.id}`
      : `${window.location.origin}/explore`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast('Share link copied to clipboard');
    } catch {
      showToast('Could not copy link');
    }
  };

  return (
    <div className="min-h-screen bg-[#0b0c0e] text-[#e4e2e4] relative overflow-x-hidden pb-28">
      {/* Subtle Ambient Background Lighting */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden z-0">
        <div className="absolute -top-48 right-1/4 w-[680px] h-[680px] rounded-full bg-[#F59E0B]/[0.045] blur-[140px]" />
        <div className="absolute top-1/3 -left-48 w-[520px] h-[520px] rounded-full bg-[#2DD4BF]/[0.03] blur-[130px]" />
        <div
          className="absolute inset-0 opacity-[0.02]"
          style={{
            backgroundImage:
              'linear-gradient(rgba(255,255,255,0.6) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.6) 1px, transparent 1px)',
            backgroundSize: '48px 48px',
          }}
        />
      </div>

      {/* Floating Toast */}
      {toast && (
        <div className="fixed bottom-20 md:bottom-8 right-6 z-[600] flex items-center gap-2.5 px-4 py-2.5 rounded-xl bg-[#16181d]/95 backdrop-blur-xl border border-[#F59E0B]/30 shadow-[0_12px_40px_rgba(0,0,0,0.55)] animate-in fade-in slide-in-from-bottom-3 duration-200">
          <span className="w-2 h-2 rounded-full bg-[#F59E0B] shadow-[0_0_8px_rgba(245,158,11,0.8)]" />
          <span className="text-xs font-semibold text-white">{toast}</span>
        </div>
      )}

      {/* Main Content Container */}
      <div className="relative z-10 max-w-[1680px] mx-auto px-4 sm:px-6 lg:px-8 pt-20 sm:pt-24 space-y-8">
        {/* Page Header */}
        <section className="flex flex-col lg:flex-row lg:items-end justify-between gap-6">
          <div className="space-y-2.5">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#F59E0B]/10 border border-[#F59E0B]/20">
              <span className="w-1.5 h-1.5 rounded-full bg-[#F59E0B] animate-pulse" />
              <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#F59E0B]">
                Curated 3D &amp; CAD Marketplace
              </span>
            </div>

            <h1 className="text-3xl sm:text-4xl lg:text-[42px] font-extrabold tracking-tight text-white leading-[1.08]">
              Explore CAD Creations
            </h1>

            <p className="text-sm text-[#9ca3af] max-w-2xl leading-relaxed">
              Discover production-ready jewellery models, mechanical assemblies, and photorealistic renders published by verified studios and designers.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3 shrink-0">
            {/* Quick live metrics pills */}
            <div className="hidden sm:flex items-center divide-x divide-white/[0.08] rounded-xl bg-[#13151a]/90 border border-white/[0.06] px-1">
              <div className="px-3.5 py-2 text-center">
                <p className="text-sm font-extrabold text-white tabular-nums leading-none">
                  {loading ? '—' : items.length}
                </p>
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-[#7c8291] mt-1">
                  Creations
                </p>
              </div>
              <div className="px-3.5 py-2 text-center">
                <p className="text-sm font-extrabold text-[#2DD4BF] tabular-nums leading-none">
                  {loading ? '—' : interactiveCount}
                </p>
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-[#7c8291] mt-1">
                  3D Live
                </p>
              </div>
              <div className="px-3.5 py-2 text-center">
                <p className="text-sm font-extrabold text-[#F59E0B] tabular-nums leading-none">
                  {loading ? '—' : creators.length}
                </p>
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-[#7c8291] mt-1">
                  Creators
                </p>
              </div>
            </div>

            <Link
              href={isAuthenticated ? '/portfolio' : '/auth/login'}
              className="px-4 py-2.5 rounded-xl bg-[#17191f] border border-white/[0.08] hover:border-white/20 text-white text-xs font-bold tracking-wide transition-all flex items-center gap-2 hover:bg-[#1e2128]"
            >
              <span className="material-symbols-outlined text-[17px] text-[#9ca3af]">folder_special</span>
              My Portfolio
            </Link>

            <Link
              href={isAuthenticated ? '/portfolio/new' : '/auth/login'}
              className="px-4 py-2.5 rounded-xl bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-xs font-extrabold tracking-wide shadow-[0_8px_24px_rgba(245,158,11,0.22)] active:scale-[0.98] transition-all flex items-center gap-1.5"
            >
              <span className="material-symbols-outlined text-[17px] font-bold">add</span>
              Publish Work
            </Link>
          </div>
        </section>

        {/* Featured Hero Spotlight Carousel */}
        <section
          onMouseEnter={() => setIsSlidePaused(true)}
          onMouseLeave={() => setIsSlidePaused(false)}
          className="relative rounded-3xl overflow-hidden bg-[#121419] border border-white/[0.07] shadow-[0_24px_80px_rgba(0,0,0,0.45)] group"
        >
          {/* Ambient glow inside hero */}
          <div className="pointer-events-none absolute -top-24 -right-24 w-96 h-96 rounded-full bg-[#F59E0B]/[0.07] blur-[100px]" />
          <div className="pointer-events-none absolute -bottom-24 left-1/3 w-80 h-80 rounded-full bg-[#2DD4BF]/[0.06] blur-[100px]" />

          <div className="relative grid grid-cols-1 lg:grid-cols-12">
            {/* Visual Side */}
            <div className="lg:col-span-7 relative h-[280px] sm:h-[360px] lg:h-[420px] bg-[#07080a] overflow-hidden">
              <ExploreImage
                key={activeSlide.id}
                src={activeSlide.image}
                alt={activeSlide.title}
                fallback="/jewelry_cad_masterpiece.png"
                className="w-full h-full object-cover object-center transition-transform duration-1000 group-hover:scale-[1.03]"
              />

              {/* Seamless vignette blending into the right dossier */}
              <div className="absolute inset-0 bg-gradient-to-r from-[#07080a]/20 via-transparent to-[#121419] hidden lg:block pointer-events-none" />
              <div className="absolute inset-0 bg-gradient-to-t from-[#121419] via-transparent to-black/30 lg:hidden pointer-events-none" />

              {/* Top Left Badges */}
              <div className="absolute top-4 left-4 sm:top-5 sm:left-5 flex flex-wrap items-center gap-2 z-10">
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#0b0c0e]/80 backdrop-blur-md border border-[#F59E0B]/30 text-[10px] font-bold uppercase tracking-[0.14em] text-[#F59E0B]">
                  <span className="material-symbols-outlined text-[13px]">verified</span>
                  {activeSlide.badge}
                </span>
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#0b0c0e]/80 backdrop-blur-md border border-[#2DD4BF]/25 text-[10px] font-bold uppercase tracking-[0.14em] text-[#2DD4BF]">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#2DD4BF] animate-pulse" />
                  {activeSlide.tolerance} Tolerance
                </span>
              </div>

              {/* Bottom Left Software Pill */}
              <div className="absolute bottom-4 left-4 sm:bottom-5 sm:left-5 z-10 flex items-center gap-2 flex-wrap">
                {activeSlide.software.map((sw) => {
                  const logo = getSoftwareLogo(sw);
                  return (
                    <span
                      key={sw}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#0b0c0e]/80 backdrop-blur-md border border-white/10 text-[10px] font-semibold text-white/90"
                    >
                      {logo && <img src={logo} alt={sw} className="w-3.5 h-3.5 rounded-sm object-contain" />}
                      {sw}
                    </span>
                  );
                })}
                <span className="hidden sm:inline-flex items-center px-2.5 py-1 rounded-lg bg-[#0b0c0e]/70 backdrop-blur-md border border-white/[0.06] text-[10px] font-medium text-[#9ca3af]">
                  {activeSlide.secondaryTag}
                </span>
              </div>
            </div>

            {/* Editorial Details Side */}
            <div className="lg:col-span-5 p-6 sm:p-8 lg:p-10 flex flex-col justify-between gap-6 relative z-10">
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#F59E0B]">
                    {activeSlide.category}
                  </span>
                  <span className="text-[10px] font-semibold text-[#6b7280] tabular-nums">
                    0{activeSlideIdx + 1} / 0{SPOTLIGHT_SLIDES.length}
                  </span>
                </div>

                <div>
                  <h2 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight leading-[1.15]">
                    {activeSlide.title}
                  </h2>
                  <p className="text-sm text-[#9ca3af] mt-3 leading-relaxed">
                    {activeSlide.subtitle}
                  </p>
                </div>

                {/* Spec Strip */}
                <div className="grid grid-cols-3 gap-2.5 pt-2">
                  {activeSlide.stats.map((stat) => (
                    <div
                      key={stat.label}
                      className="rounded-xl bg-white/[0.03] border border-white/[0.06] px-3 py-2.5"
                    >
                      <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-[#6b7280]">
                        {stat.label}
                      </p>
                      <p
                        className={`text-xs sm:text-[13px] font-bold mt-1 truncate ${
                          stat.accent === 'cyan'
                            ? 'text-[#2DD4BF]'
                            : stat.accent === 'amber'
                              ? 'text-[#F59E0B]'
                              : 'text-white'
                        }`}
                      >
                        {stat.value}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-5">
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
                  <Link
                    href={activeSlide.studioHref}
                    className="flex-1 px-5 py-3 rounded-xl bg-gradient-to-r from-[#F59E0B] to-[#fbbf24] hover:brightness-110 text-[#0b0c0e] text-xs font-extrabold uppercase tracking-[0.1em] shadow-[0_8px_28px_rgba(245,158,11,0.24)] active:scale-[0.98] transition-all flex items-center justify-center gap-2"
                  >
                    <span className="material-symbols-outlined text-[18px]">view_in_ar</span>
                    Open 3D Studio
                  </Link>

                  <Link
                    href={activeSlide.secondaryHref}
                    className="px-5 py-3 rounded-xl bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] hover:border-white/20 text-white text-xs font-bold uppercase tracking-[0.08em] transition-all flex items-center justify-center gap-2"
                  >
                    {activeSlide.secondaryLabel}
                    <span className="material-symbols-outlined text-[16px] text-[#9ca3af]">arrow_forward</span>
                  </Link>
                </div>

                {/* Slide Selector Dots / Thumbnails */}
                <div className="flex items-center justify-between gap-3 pt-1 border-t border-white/[0.06]">
                  <div className="flex items-center gap-2">
                    {SPOTLIGHT_SLIDES.map((slide, idx) => (
                      <button
                        key={slide.id}
                        type="button"
                        onClick={() => setActiveSlideIdx(idx)}
                        aria-label={`View spotlight ${slide.title}`}
                        className={`h-1.5 rounded-full transition-all duration-300 cursor-pointer ${
                          idx === activeSlideIdx
                            ? 'w-8 bg-[#F59E0B]'
                            : 'w-2.5 bg-white/15 hover:bg-white/30'
                        }`}
                      />
                    ))}
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        setActiveSlideIdx((prev) => (prev - 1 + SPOTLIGHT_SLIDES.length) % SPOTLIGHT_SLIDES.length)
                      }
                      aria-label="Previous spotlight"
                      className="w-7 h-7 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] border border-white/[0.06] flex items-center justify-center text-white/70 hover:text-white transition-colors cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]">chevron_left</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveSlideIdx((prev) => (prev + 1) % SPOTLIGHT_SLIDES.length)}
                      aria-label="Next spotlight"
                      className="w-7 h-7 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] border border-white/[0.06] flex items-center justify-center text-white/70 hover:text-white transition-colors cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]">chevron_right</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Sticky Filter & Discovery Bar */}
        <section className="sticky top-16 z-30 -mx-4 sm:-mx-6 lg:-mx-8 px-4 sm:px-6 lg:px-8 py-3 bg-[#0b0c0e]/85 backdrop-blur-xl border-y border-white/[0.06]">
          <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3">
            {/* Category Pills */}
            <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5 xl:pb-0">
              {CATEGORY_TABS.map((tab) => {
                const isActive = selectedCategory === tab.id && !showSavedOnly;
                const count = categoryCounts[tab.id];
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => {
                      setShowSavedOnly(false);
                      setSelectedCategory(tab.id);
                    }}
                    className={`shrink-0 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-[11px] font-bold tracking-wide transition-all cursor-pointer border ${
                      isActive
                        ? 'bg-[#F59E0B] text-[#0b0c0e] border-[#F59E0B] shadow-[0_4px_16px_rgba(245,158,11,0.28)]'
                        : 'bg-[#14161b] text-[#a1a8b5] border-white/[0.06] hover:text-white hover:border-white/15 hover:bg-[#1a1d24]'
                    }`}
                  >
                    <span className="material-symbols-outlined text-[15px]">{tab.icon}</span>
                    <span>{tab.label}</span>
                    {!loading && count > 0 && (
                      <span
                        className={`ml-0.5 px-1.5 py-[2px] rounded-full text-[9px] font-extrabold tabular-nums ${
                          isActive ? 'bg-black/15 text-[#0b0c0e]' : 'bg-white/[0.06] text-[#8b92a1]'
                        }`}
                      >
                        {count}
                      </span>
                    )}
                  </button>
                );
              })}

              <button
                type="button"
                onClick={() => setShowSavedOnly((prev) => !prev)}
                className={`shrink-0 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-[11px] font-bold tracking-wide transition-all cursor-pointer border ${
                  showSavedOnly
                    ? 'bg-[#2DD4BF] text-[#0b0c0e] border-[#2DD4BF] shadow-[0_4px_16px_rgba(45,212,191,0.25)]'
                    : 'bg-[#14161b] text-[#a1a8b5] border-white/[0.06] hover:text-white hover:border-white/15 hover:bg-[#1a1d24]'
                }`}
              >
                <span className="material-symbols-outlined text-[15px]">bookmark</span>
                <span>Saved</span>
                {savedIds.length > 0 && (
                  <span
                    className={`ml-0.5 px-1.5 py-[2px] rounded-full text-[9px] font-extrabold tabular-nums ${
                      showSavedOnly ? 'bg-black/15 text-[#0b0c0e]' : 'bg-white/[0.06] text-[#8b92a1]'
                    }`}
                  >
                    {savedIds.length}
                  </span>
                )}
              </button>
            </div>

            {/* Search, Sort & Layout Switcher */}
            <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 shrink-0">
              <div className="relative flex-1 sm:w-60 lg:w-64">
                <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-[17px] text-[#6b7280] pointer-events-none">
                  search
                </span>
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Filter by title, software, creator..."
                  className="w-full h-9 pl-9 pr-8 rounded-xl bg-[#14161b] border border-white/[0.07] text-xs text-white placeholder:text-[#6b7280] focus:outline-none focus:border-[#F59E0B]/60 focus:ring-1 focus:ring-[#F59E0B]/30 transition-all"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery('')}
                    aria-label="Clear search"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#6b7280] hover:text-white transition-colors cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[15px]">close</span>
                  </button>
                )}
              </div>

              <div className="relative">
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as SortMode)}
                  aria-label="Sort creations"
                  className="h-9 appearance-none rounded-xl bg-[#14161b] border border-white/[0.07] pl-3 pr-8 text-[11px] font-bold text-white/90 focus:outline-none focus:border-[#F59E0B]/60 cursor-pointer hover:border-white/20 transition-colors"
                >
                  <option value="newest">Newest First</option>
                  <option value="interactive">3D Interactive First</option>
                  <option value="price">Price: High to Low</option>
                  <option value="title">Title: A → Z</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-[16px] text-[#6b7280] pointer-events-none">
                  expand_more
                </span>
              </div>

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
            </div>
          </div>
        </section>

        {/* Main Gallery Section */}
        <section className="space-y-5">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <span className="material-symbols-outlined text-[#F59E0B] text-[22px]">view_quilt</span>
              <h2 className="text-lg sm:text-xl font-bold text-white tracking-tight">
                {showSavedOnly
                  ? 'Saved Collection'
                  : selectedCategory === 'All'
                    ? 'Community Showcase'
                    : `${selectedCategory} Creations`}
              </h2>
            </div>

            {!loading && (
              <div className="flex items-center gap-3">
                <span className="text-xs font-medium text-[#7c8291] tabular-nums">
                  Showing <strong className="text-white">{filteredItems.length}</strong> of {items.length}
                </span>
                {(selectedCategory !== 'All' || searchQuery || showSavedOnly) && (
                  <button
                    type="button"
                    onClick={resetFilters}
                    className="text-[11px] font-bold text-[#F59E0B] hover:text-[#fbbf24] transition-colors cursor-pointer"
                  >
                    Reset
                  </button>
                )}
              </div>
            )}
          </div>

          {/* Loading Skeleton */}
          {loading && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5">
              {Array.from({ length: 8 }).map((_, idx) => (
                <div
                  key={idx}
                  className="rounded-2xl overflow-hidden bg-[#121419] border border-white/[0.06]"
                >
                  <div className="aspect-[4/3] bg-white/[0.04] skeleton-shimmer" />
                  <div className="p-4 space-y-3">
                    <div className="h-3 w-20 rounded bg-white/[0.08] skeleton-shimmer" />
                    <div className="h-4 w-3/4 rounded bg-white/[0.08] skeleton-shimmer" />
                    <div className="flex items-center justify-between pt-2 border-t border-white/[0.05]">
                      <div className="flex items-center gap-2">
                        <div className="w-6 h-6 rounded-full bg-white/[0.08] skeleton-shimmer" />
                        <div className="h-3 w-20 rounded bg-white/[0.08] skeleton-shimmer" />
                      </div>
                      <div className="h-4 w-12 rounded bg-white/[0.08] skeleton-shimmer" />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Error State */}
          {!loading && errorMsg && (
            <div className="rounded-2xl bg-[#14161b] border border-red-500/20 p-10 text-center space-y-3">
              <span className="material-symbols-outlined text-4xl text-red-400">cloud_off</span>
              <h3 className="text-base font-bold text-white">Couldn&apos;t load creations</h3>
              <p className="text-xs text-[#9ca3af] max-w-md mx-auto">{errorMsg}</p>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="mt-2 inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white/[0.06] hover:bg-white/[0.12] border border-white/10 text-xs font-bold text-white transition-colors cursor-pointer"
              >
                <span className="material-symbols-outlined text-[16px]">refresh</span>
                Try Again
              </button>
            </div>
          )}

          {/* Empty State */}
          {!loading && !errorMsg && filteredItems.length === 0 && (
            <div className="rounded-3xl bg-[#121419] border border-dashed border-white/[0.1] p-12 sm:p-16 text-center space-y-4">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-white/[0.04] border border-white/[0.08] flex items-center justify-center">
                <span className="material-symbols-outlined text-3xl text-[#F59E0B]/70">
                  {showSavedOnly ? 'bookmark_border' : 'search_off'}
                </span>
              </div>
              <div className="space-y-1">
                <h3 className="text-lg font-bold text-white">
                  {showSavedOnly ? 'No saved creations yet' : 'No matching creations found'}
                </h3>
                <p className="text-xs text-[#8b92a1] max-w-md mx-auto leading-relaxed">
                  {showSavedOnly
                    ? 'Bookmark any CAD model or render in the showcase to quickly find it again later.'
                    : 'Try adjusting your search keywords, switching categories, or clearing active filters.'}
                </p>
              </div>
              <div className="flex items-center justify-center gap-3 pt-2">
                {(selectedCategory !== 'All' || searchQuery || showSavedOnly) && (
                  <button
                    type="button"
                    onClick={resetFilters}
                    className="px-4 py-2.5 rounded-xl bg-white/[0.06] hover:bg-white/[0.12] border border-white/10 text-xs font-bold text-white transition-colors cursor-pointer"
                  >
                    Clear Filters
                  </button>
                )}
                <Link
                  href={isAuthenticated ? '/portfolio/new' : '/auth/login'}
                  className="px-4 py-2.5 rounded-xl bg-[#F59E0B] text-[#0b0c0e] text-xs font-extrabold hover:bg-[#fbbf24] transition-colors inline-flex items-center gap-1.5"
                >
                  <span className="material-symbols-outlined text-[16px]">add</span>
                  Publish First Creation
                </Link>
              </div>
            </div>
          )}

          {/* Gallery Grid / Compact / List */}
          {!loading && !errorMsg && filteredItems.length > 0 && viewMode !== 'list' && (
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
                const isSaved = savedIds.includes(item.id);
                const hasCad = Boolean(meta.cadFile);
                const primarySoftware = meta.software ? meta.software.split(',')[0].trim() : '';
                const swLogo = primarySoftware ? getSoftwareLogo(primarySoftware) : null;
                const categoryLabel = meta.category || item.category || 'CAD Design';
                const creatorName = item.designer?.fullName || 'Anonymous Creator';

                return (
                  <article
                    key={item.id}
                    onClick={() => openModal(item, 'render')}
                    className="group relative flex flex-col rounded-2xl overflow-hidden bg-[#13151a] border border-white/[0.06] hover:border-[#F59E0B]/40 hover:bg-[#161920] transition-all duration-300 cursor-pointer shadow-[0_8px_30px_rgba(0,0,0,0.28)] hover:shadow-[0_18px_48px_rgba(0,0,0,0.5)] hover:-translate-y-0.5"
                  >
                    {/* Media Frame */}
                    <div
                      className={`relative w-full overflow-hidden bg-[#0a0b0d] ${
                        viewMode === 'compact' ? 'aspect-square' : 'aspect-[4/3]'
                      }`}
                    >
                      <ExploreImage
                        src={coverImg}
                        alt={item.title || 'CAD creation'}
                        fallback={fallbackImg}
                        className="w-full h-full object-cover object-center group-hover:scale-[1.06] transition-transform duration-700"
                      />

                      {/* Soft top & bottom gradient for crisp contrast */}
                      <div className="pointer-events-none absolute inset-x-0 top-0 h-16 bg-gradient-to-b from-black/60 to-transparent" />
                      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-[#13151a]/90 via-[#13151a]/25 to-transparent" />

                      {/* Top Badges */}
                      <div className="absolute top-3 left-3 flex items-center gap-1.5 z-10">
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

                      {/* Bookmark Toggle */}
                      <button
                        type="button"
                        onClick={(e) => toggleSave(e, item.id)}
                        title={isSaved ? 'Remove bookmark' : 'Save creation'}
                        className={`absolute top-3 right-3 z-10 w-8 h-8 rounded-full backdrop-blur-md border flex items-center justify-center transition-all cursor-pointer ${
                          isSaved
                            ? 'bg-[#F59E0B] border-[#F59E0B] text-[#0b0c0e] opacity-100'
                            : 'bg-[#0b0c0e]/75 border-white/15 text-white/80 hover:text-white hover:border-white/35 opacity-0 group-hover:opacity-100 focus:opacity-100'
                        }`}
                      >
                        <span
                          className="material-symbols-outlined text-[16px]"
                          style={isSaved ? { fontVariationSettings: "'FILL' 1" } : undefined}
                        >
                          bookmark
                        </span>
                      </button>

                      {/* Hover Quick Actions Bar */}
                      <div className="absolute inset-x-3 bottom-3 z-10 flex items-center justify-between gap-2 opacity-0 translate-y-1.5 group-hover:opacity-100 group-hover:translate-y-0 transition-all duration-200">
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0b0c0e]/85 backdrop-blur-md border border-white/15 text-[10px] font-bold text-white">
                          <span className="material-symbols-outlined text-[14px] text-[#F59E0B]">visibility</span>
                          Inspect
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
                            <span className="material-symbols-outlined text-[14px]">3d_rotation</span>
                            3D View
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Card Details */}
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
                          {item.title || 'Untitled CAD Design'}
                        </h3>

                        {viewMode !== 'compact' && meta.narrative && (
                          <p className="text-[12px] text-[#8b92a1] line-clamp-1 leading-relaxed">
                            {meta.narrative}
                          </p>
                        )}
                      </div>

                      <div className="flex items-center justify-between gap-2 pt-3 border-t border-white/[0.06]">
                        <div className="flex items-center gap-2 min-w-0">
                          <div className="w-6 h-6 rounded-full bg-[#F59E0B]/15 border border-[#F59E0B]/25 flex items-center justify-center overflow-hidden shrink-0">
                            {item.designer?.avatarUrl ? (
                              <img
                                src={item.designer.avatarUrl}
                                alt={creatorName}
                                className="w-full h-full object-cover"
                              />
                            ) : (
                              <span className="text-[10px] font-extrabold text-[#F59E0B]">
                                {creatorName.charAt(0).toUpperCase()}
                              </span>
                            )}
                          </div>
                          <span className="text-[11px] font-semibold text-[#c5cad3] truncate">
                            {creatorName}
                          </span>
                        </div>

                        {meta.price !== null ? (
                          <span className="shrink-0 px-2 py-0.5 rounded-md bg-[#F59E0B]/12 border border-[#F59E0B]/25 text-[11px] font-extrabold text-[#F59E0B] tabular-nums">
                            ${meta.price.toLocaleString()}
                          </span>
                        ) : (
                          <span className="shrink-0 px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.07] text-[10px] font-bold text-[#8b92a1]">
                            Showcase
                          </span>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}

          {/* List / Detail View */}
          {!loading && !errorMsg && filteredItems.length > 0 && viewMode === 'list' && (
            <div className="space-y-3">
              {filteredItems.map(({ item, meta }) => {
                const fallbackImg = getFallbackImage(item.id);
                const coverImg = item.images?.[0] || fallbackImg;
                const isSaved = savedIds.includes(item.id);
                const hasCad = Boolean(meta.cadFile);
                const categoryLabel = meta.category || item.category || 'CAD Design';
                const creatorName = item.designer?.fullName || 'Anonymous Creator';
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
                    <div className="relative w-full sm:w-52 md:w-60 aspect-[16/10] sm:aspect-[4/3] rounded-xl overflow-hidden bg-[#0a0b0d] shrink-0">
                      <ExploreImage
                        src={coverImg}
                        alt={item.title || 'CAD creation'}
                        fallback={fallbackImg}
                        className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                      />
                      {hasCad && (
                        <span className="absolute top-2.5 left-2.5 inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#0b0c0e]/85 backdrop-blur-md border border-[#2DD4BF]/35 text-[9px] font-bold uppercase tracking-[0.12em] text-[#2DD4BF]">
                          <span className="material-symbols-outlined text-[12px]">deployed_code</span>
                          3D Ready
                        </span>
                      )}
                    </div>

                    <div className="flex-1 min-w-0 flex flex-col justify-between gap-3 py-0.5">
                      <div className="space-y-2">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <span className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#2DD4BF]">
                              {categoryLabel}
                            </span>
                            <h3 className="text-base sm:text-lg font-bold text-white group-hover:text-[#F59E0B] transition-colors truncate mt-0.5">
                              {item.title || 'Untitled CAD Design'}
                            </h3>
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            {meta.price !== null ? (
                              <span className="px-2.5 py-1 rounded-lg bg-[#F59E0B]/12 border border-[#F59E0B]/25 text-xs font-extrabold text-[#F59E0B] tabular-nums">
                                ${meta.price.toLocaleString()}
                              </span>
                            ) : (
                              <span className="px-2.5 py-1 rounded-lg bg-white/[0.04] border border-white/[0.07] text-[10px] font-bold text-[#9ca3af]">
                                Showcase
                              </span>
                            )}
                            <button
                              type="button"
                              onClick={(e) => toggleSave(e, item.id)}
                              className={`w-8 h-8 rounded-lg border flex items-center justify-center transition-colors cursor-pointer ${
                                isSaved
                                  ? 'bg-[#F59E0B]/15 border-[#F59E0B]/40 text-[#F59E0B]'
                                  : 'bg-white/[0.03] border-white/[0.07] text-[#8b92a1] hover:text-white'
                              }`}
                            >
                              <span
                                className="material-symbols-outlined text-[16px]"
                                style={isSaved ? { fontVariationSettings: "'FILL' 1" } : undefined}
                              >
                                bookmark
                              </span>
                            </button>
                          </div>
                        </div>

                        <p className="text-xs text-[#9ca3af] line-clamp-2 leading-relaxed">
                          {meta.narrative || 'Published to the CADOnce community gallery for inspection and portfolio showcase.'}
                        </p>

                        {softwareList.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5">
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
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className="w-7 h-7 rounded-full bg-[#F59E0B]/15 border border-[#F59E0B]/25 flex items-center justify-center overflow-hidden shrink-0">
                            {item.designer?.avatarUrl ? (
                              <img src={item.designer.avatarUrl} alt={creatorName} className="w-full h-full object-cover" />
                            ) : (
                              <span className="text-[10px] font-extrabold text-[#F59E0B]">
                                {creatorName.charAt(0).toUpperCase()}
                              </span>
                            )}
                          </div>
                          <div className="min-w-0">
                            <p className="text-xs font-semibold text-white truncate">{creatorName}</p>
                            <p className="text-[10px] text-[#6b7280]">{formatDate(item.created_at || item.createdAt)}</p>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          {hasCad && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                openModal(item, '3d');
                              }}
                              className="px-3 py-1.5 rounded-lg bg-[#2DD4BF]/15 border border-[#2DD4BF]/30 text-[#2DD4BF] text-[11px] font-bold hover:bg-[#2DD4BF]/25 transition-colors cursor-pointer"
                            >
                              3D View
                            </button>
                          )}
                          <span className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-white/[0.05] text-white text-[11px] font-bold group-hover:bg-[#F59E0B] group-hover:text-[#0b0c0e] transition-colors">
                            Inspect
                            <span className="material-symbols-outlined text-[14px]">arrow_forward</span>
                          </span>
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* Featured Creators Strip (Powered by Real Portfolio Data) */}
        {!loading && creators.length > 0 && (
          <section className="space-y-4 pt-4">
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-2.5">
                <span className="material-symbols-outlined text-[#F59E0B] text-[22px]">workspace_premium</span>
                <h2 className="text-lg sm:text-xl font-bold text-white tracking-tight">Featured Creators</h2>
              </div>
              <Link
                href={isAuthenticated ? '/portfolio' : '/auth/login'}
                className="text-xs font-bold text-[#F59E0B] hover:text-[#fbbf24] inline-flex items-center gap-1 transition-colors"
              >
                Manage Portfolio
                <span className="material-symbols-outlined text-[15px]">arrow_forward</span>
              </Link>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
              {creators.map((creator) => (
                <div
                  key={creator.id}
                  className="rounded-2xl bg-[#13151a] border border-white/[0.06] hover:border-[#F59E0B]/30 p-4 flex flex-col justify-between gap-4 transition-all group"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-11 h-11 rounded-full bg-[#F59E0B]/15 border border-[#F59E0B]/30 flex items-center justify-center overflow-hidden shrink-0">
                      {creator.avatarUrl ? (
                        <img src={creator.avatarUrl} alt={creator.name} className="w-full h-full object-cover" />
                      ) : (
                        <span className="text-sm font-extrabold text-[#F59E0B]">
                          {creator.name.charAt(0).toUpperCase()}
                        </span>
                      )}
                    </div>
                    <div className="min-w-0">
                      <p className="text-xs font-bold text-white truncate flex items-center gap-1">
                        <span className="truncate">{creator.name}</span>
                        <span className="material-symbols-outlined text-[13px] text-[#2DD4BF] shrink-0">verified</span>
                      </p>
                      <p className="text-[10px] text-[#7c8291] truncate mt-0.5">{creator.specialty}</p>
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-3 border-t border-white/[0.06]">
                    <span className="text-[10px] font-bold text-[#9ca3af] tabular-nums">
                      {creator.count} {creator.count === 1 ? 'Work' : 'Works'}
                    </span>
                    {creator.hasPortfolioId ? (
                      <Link
                        href={`/portfolio/${encodeURIComponent(creator.id)}`}
                        className="text-[10px] font-extrabold text-[#F59E0B] hover:text-[#fbbf24] inline-flex items-center gap-0.5 transition-colors"
                      >
                        View
                        <span className="material-symbols-outlined text-[13px]">chevron_right</span>
                      </Link>
                    ) : creator.email ? (
                      <Link
                        href={`/inbox/compose?to=${encodeURIComponent(creator.email)}`}
                        className="text-[10px] font-extrabold text-[#F59E0B] hover:text-[#fbbf24] inline-flex items-center gap-0.5 transition-colors"
                      >
                        Contact
                        <span className="material-symbols-outlined text-[13px]">chevron_right</span>
                      </Link>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Bottom Creator CTA Banner */}
        <section className="rounded-3xl bg-gradient-to-br from-[#16181f] via-[#121419] to-[#0f1115] border border-white/[0.07] p-6 sm:p-8 flex flex-col md:flex-row md:items-center justify-between gap-6 relative overflow-hidden">
          <div className="pointer-events-none absolute right-0 top-0 bottom-0 w-72 bg-gradient-to-l from-[#F59E0B]/[0.08] to-transparent" />
          <div className="space-y-1.5 relative z-10 max-w-xl">
            <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#F59E0B]">
              Built for Studios &amp; Designers
            </p>
            <h3 className="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
              Showcase your precision CAD work to global clients
            </h3>
            <p className="text-xs sm:text-sm text-[#9ca3af] leading-relaxed">
              Upload high-resolution renders alongside interactive 3D models with 0% platform commission on direct client inquiries.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 relative z-10 shrink-0">
            <Link
              href="/render"
              className="px-5 py-3 rounded-xl bg-white/[0.05] hover:bg-white/[0.1] border border-white/[0.08] text-white text-xs font-bold transition-all flex items-center gap-2"
            >
              <span className="material-symbols-outlined text-[17px] text-[#2DD4BF]">view_in_ar</span>
              Try 3D Studio
            </Link>
            <Link
              href={isAuthenticated ? '/portfolio/new' : '/auth/login'}
              className="px-5 py-3 rounded-xl bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-xs font-extrabold shadow-[0_8px_24px_rgba(245,158,11,0.22)] transition-all flex items-center gap-2"
            >
              <span className="material-symbols-outlined text-[17px]">upload</span>
              Publish Creation
            </Link>
          </div>
        </section>
      </div>

      {/* Quick Inspect Detail Modal */}
      {selectedItem &&
        (() => {
          const meta = parseDescription(selectedItem.description, selectedItem.price);
          const fallbackImg = getFallbackImage(selectedItem.id);
          const imagesList = selectedItem.images?.length ? selectedItem.images : [fallbackImg];
          const hasCad = Boolean(meta.cadFile);
          const isSaved = savedIds.includes(selectedItem.id);
          const creatorName = selectedItem.designer?.fullName || 'Anonymous Creator';
          const softwareList = meta.software
            ? meta.software
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean)
            : [];

          return (
            <div className="fixed inset-0 z-[500] flex items-center justify-center p-3 sm:p-6">
              {/* Backdrop */}
              <div
                className="absolute inset-0 bg-black/85 backdrop-blur-md animate-in fade-in duration-200"
                onClick={closeModal}
              />

              {/* Dialog */}
              <div className="relative w-full max-w-6xl max-h-[90vh] bg-[#111318] border border-white/[0.1] rounded-3xl overflow-hidden shadow-[0_32px_100px_rgba(0,0,0,0.8)] flex flex-col lg:flex-row animate-in fade-in zoom-in-95 duration-200">
                {/* Close button */}
                <button
                  type="button"
                  onClick={closeModal}
                  aria-label="Close modal"
                  className="absolute top-4 right-4 z-50 w-9 h-9 rounded-full bg-[#0b0c0e]/80 backdrop-blur-md border border-white/15 text-white/80 hover:text-white hover:border-white/40 flex items-center justify-center transition-all cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[20px]">close</span>
                </button>

                {/* Left Media Stage */}
                <div className="flex-1 bg-[#07080a] relative flex flex-col min-h-[300px] sm:min-h-[420px] lg:min-h-[580px] lg:border-r border-white/[0.07]">
                  {/* Media Mode Toggle */}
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

                  {/* Stage Body */}
                  <div className="flex-1 relative flex items-center justify-center overflow-hidden p-4 sm:p-6">
                    {activeMediaTab === '3d' && hasCad ? (
                      <div className="w-full h-full min-h-[340px] pt-10">
                        <ViewportCanvas
                          fileUrl={meta.cadFile}
                          metalType="gold"
                          isAutoRotate={true}
                        />
                      </div>
                    ) : (
                      <>
                        <ExploreImage
                          src={imagesList[activeImageIdx] || fallbackImg}
                          alt={selectedItem.title || 'CAD Render'}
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

                  {/* Thumbnail Strip */}
                  {activeMediaTab === 'render' && imagesList.length > 1 && (
                    <div className="px-4 py-3 border-t border-white/[0.06] bg-[#0b0c0e]/80 flex items-center gap-2 overflow-x-auto no-scrollbar">
                      {imagesList.map((imgUrl, idx) => (
                        <button
                          key={`${imgUrl}-${idx}`}
                          type="button"
                          onClick={() => setActiveImageIdx(idx)}
                          className={`relative w-14 h-14 rounded-lg overflow-hidden shrink-0 border-2 transition-all cursor-pointer ${
                            idx === activeImageIdx
                              ? 'border-[#F59E0B] opacity-100'
                              : 'border-transparent opacity-55 hover:opacity-90'
                          }`}
                        >
                          <img src={imgUrl} alt={`View ${idx + 1}`} className="w-full h-full object-cover" />
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {/* Right Dossier Panel */}
                <div className="w-full lg:w-[370px] shrink-0 bg-[#12141a] p-6 sm:p-7 overflow-y-auto flex flex-col justify-between gap-6">
                  <div className="space-y-5">
                    {/* Header meta */}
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
                        {selectedItem.title || 'Untitled CAD Design'}
                      </h2>
                      <p className="text-[11px] font-medium text-[#6b7280]">
                        Published {formatDate(selectedItem.created_at || selectedItem.createdAt)}
                      </p>
                    </div>

                    {/* Creator Card */}
                    <div className="rounded-2xl bg-white/[0.03] border border-white/[0.07] p-4 space-y-3.5">
                      <div className="flex items-center gap-3">
                        <div className="w-11 h-11 rounded-full bg-[#F59E0B]/15 border border-[#F59E0B]/30 flex items-center justify-center overflow-hidden shrink-0">
                          {selectedItem.designer?.avatarUrl ? (
                            <img
                              src={selectedItem.designer.avatarUrl}
                              alt={creatorName}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <span className="text-sm font-extrabold text-[#F59E0B]">
                              {creatorName.charAt(0).toUpperCase()}
                            </span>
                          )}
                        </div>
                        <div className="min-w-0">
                          <p className="text-sm font-bold text-white truncate flex items-center gap-1">
                            <span className="truncate">{creatorName}</span>
                            <span className="material-symbols-outlined text-[14px] text-[#2DD4BF]">verified</span>
                          </p>
                          <p className="text-[11px] text-[#8b92a1] truncate">
                            {selectedItem.designer?.specialty || 'CAD Designer'}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {selectedItem.designer?.email && (
                          <Link
                            href={`/inbox/compose?to=${encodeURIComponent(selectedItem.designer.email)}&subject=${encodeURIComponent(`Inquiry: ${selectedItem.title || 'CAD Creation'}`)}`}
                            className="flex-1 py-2.5 rounded-xl bg-[#F59E0B] hover:bg-[#fbbf24] text-[#0b0c0e] text-[11px] font-extrabold tracking-wide flex items-center justify-center gap-1.5 transition-colors"
                          >
                            <span className="material-symbols-outlined text-[16px]">mail</span>
                            Contact Creator
                          </Link>
                        )}
                        {selectedItem.designer_id && (
                          <Link
                            href={`/portfolio/${encodeURIComponent(selectedItem.designer_id)}`}
                            className={`${
                              selectedItem.designer?.email ? '' : 'flex-1'
                            } px-3.5 py-2.5 rounded-xl bg-white/[0.05] hover:bg-white/[0.1] border border-white/[0.08] text-white text-[11px] font-bold flex items-center justify-center gap-1 transition-colors`}
                          >
                            Portfolio
                          </Link>
                        )}
                      </div>
                    </div>

                    {/* Software Stack */}
                    {softwareList.length > 0 && (
                      <div className="space-y-2">
                        <h4 className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#6b7280]">
                          Software &amp; Pipeline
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

                    {/* Narrative */}
                    <div className="space-y-2">
                      <h4 className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#6b7280]">
                        Project Notes
                      </h4>
                      <p className="text-xs text-[#b5bbc7] leading-relaxed whitespace-pre-wrap">
                        {meta.narrative || 'No additional project notes provided for this creation.'}
                      </p>
                    </div>
                  </div>

                  {/* Modal Footer Actions */}
                  <div className="pt-4 border-t border-white/[0.07] flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => toggleSave(null, selectedItem.id)}
                      className={`flex-1 py-2.5 rounded-xl border text-[11px] font-bold flex items-center justify-center gap-1.5 transition-colors cursor-pointer ${
                        isSaved
                          ? 'bg-[#F59E0B]/15 border-[#F59E0B]/40 text-[#F59E0B]'
                          : 'bg-white/[0.04] hover:bg-white/[0.08] border-white/[0.08] text-white'
                      }`}
                    >
                      <span
                        className="material-symbols-outlined text-[16px]"
                        style={isSaved ? { fontVariationSettings: "'FILL' 1" } : undefined}
                      >
                        bookmark
                      </span>
                      {isSaved ? 'Saved' : 'Save'}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleShareItem(selectedItem)}
                      className="flex-1 py-2.5 rounded-xl bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-white text-[11px] font-bold flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]">share</span>
                      Share
                    </button>
                    <Link
                      href="/render"
                      className="w-10 h-10 rounded-xl bg-[#2DD4BF]/12 hover:bg-[#2DD4BF]/25 border border-[#2DD4BF]/30 text-[#2DD4BF] flex items-center justify-center transition-colors shrink-0"
                      title="Open 3D Studio"
                    >
                      <span className="material-symbols-outlined text-[18px]">view_in_ar</span>
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          );
        })()}
    </div>
  );
}
