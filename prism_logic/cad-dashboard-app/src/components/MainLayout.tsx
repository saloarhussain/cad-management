'use client';

import { usePathname } from 'next/navigation';
import { useAuth } from '@/components/AuthProvider';
import { useSidebar } from '@/components/SidebarContext';
import { PageBreadcrumbs } from '@/components/PageBreadcrumbs';

export default function MainLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { isAuthenticated } = useAuth();
  const { isCollapsed } = useSidebar();
  
  // Pages that should NEVER have sidebar padding (Auth, Setup, Public tools, etc.)
  const isAuthPage = pathname?.startsWith('/auth');
  const isPublicStandalone = pathname === '/pricing' || pathname?.startsWith('/transfer/') || pathname?.startsWith('/ai') || pathname === '/home';
  
  // Only apply padding if authenticated and NOT on a standalone or auth page
  const shouldHavePadding = isAuthenticated && !isAuthPage && !isPublicStandalone;

  return (
    <main className={`${shouldHavePadding ? (isCollapsed ? 'md:pl-20' : 'md:pl-64') : 'md:pl-0'} ${shouldHavePadding ? 'pt-10' : ''} min-h-screen transition-all duration-300 ease-in-out bg-background`}>
      {shouldHavePadding && <PageBreadcrumbs />}
      {children}
    </main>
  );
}
