"use client";
import React, { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { CountrySearch } from '@/components/CountrySearch';
import { getTaxIdLabel } from '@/lib/tax';
import {
  BankAccountInfo,
  extractProjectPaymentPrefs,
  extractReceivingAccounts,
  normalizeSellerOrgSettings,
  renderInvoiceHtml,
} from '@/lib/invoiceTemplate';

interface NoirCheckboxProps {
  checked: boolean;
  indeterminate?: boolean;
  onChange: () => void;
  ariaLabel: string;
}

function NoirCheckbox({ checked, indeterminate = false, onChange, ariaLabel }: NoirCheckboxProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);

  const isActive = checked || indeterminate;

  return (
    <span
      className="relative inline-flex items-center justify-center w-4 h-4 shrink-0"
      onClick={(e) => e.stopPropagation()}
    >
      <input
        ref={inputRef}
        type="checkbox"
        aria-label={ariaLabel}
        checked={checked}
        onChange={onChange}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        onClick={onChange}
        className={`w-4 h-4 rounded-[4px] border flex items-center justify-center cursor-pointer transition-all duration-150 peer-focus-visible:ring-2 peer-focus-visible:ring-[#facc15]/30 ${
          isActive
            ? 'bg-[#facc15] border-[#facc15] text-[#0b0c0e]'
            : 'bg-[#101216] border-[#3f4451] hover:border-[#facc15]/60'
        }`}
      >
        {indeterminate ? (
          <svg className="w-3 h-3" viewBox="0 0 16 16" fill="currentColor">
            <rect x="3" y="7" width="10" height="2" rx="1" />
          </svg>
        ) : checked ? (
          <svg className="w-3 h-3" viewBox="0 0 16 16" fill="currentColor">
            <path d="M12.207 4.793a1 1 0 010 1.414l-5 5a1 1 0 01-1.414 0l-2-2a1 1 0 011.414-1.414L6.5 9.086l4.293-4.293a1 1 0 011.414 0z" />
          </svg>
        ) : null}
      </span>
    </span>
  );
}

export default function ClientDossierPage() {
  const params = useParams();
  const router = useRouter();
  const [client, setClient] = useState<any>(null);
  const [projects, setProjects] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [isEditing, setIsEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [copiedPortal, setCopiedPortal] = useState(false);
  const [copiedIntakeBtn, setCopiedIntakeBtn] = useState(false);
  const [activeTab, setActiveTab] = useState<'profile' | 'projects'>('profile');
  const [selectedProjectIds, setSelectedProjectIds] = useState<Set<string>>(new Set());
  const [showInvoiceModal, setShowInvoiceModal] = useState(false);
  const [combinedInvoiceNo, setCombinedInvoiceNo] = useState('');
  const [isSendingInvoice, setIsSendingInvoice] = useState(false);
  const [sellerOrgSettings, setSellerOrgSettings] = useState<Record<string, any>>({});
  const [receivingAccounts, setReceivingAccounts] = useState<BankAccountInfo[]>([]);
  const [selectedBankId, setSelectedBankId] = useState<string>('custom');
  const [selectedPaymentMode, setSelectedPaymentMode] = useState<string>('Direct Bank Transfer');
  const [savingBankToSettings, setSavingBankToSettings] = useState(false);
  const [customBank, setCustomBank] = useState({
    bankName: '',
    holder: '',
    value: '',
    routing: '',
  });
  const combinedInvoiceIframeRef = useRef<HTMLIFrameElement>(null);

  const [formData, setFormData] = useState({
    name: '',
    companyName: '',
    email: '',
    mobile: '',
    country: '',
    website: '',
    platform: '',
    taxId: '',
    address: '',
    city: '',
    state: '',
    pincode: '',
  });

  useEffect(() => {
    const fetchClient = async () => {
      const { getDb, getMySettings } = await import('@/app/actions');
      const [db, settingsRes] = await Promise.all([getDb(), getMySettings()]);

      if (settingsRes?.success && settingsRes.settings) {
        setSellerOrgSettings(normalizeSellerOrgSettings(settingsRes.settings));
        const accounts = extractReceivingAccounts(settingsRes.settings);
        setReceivingAccounts(accounts);
        const firstBank = accounts.find((a) =>
          String(a.type || '').toLowerCase().includes('bank')
        );
        if (firstBank) {
          setSelectedBankId(String(firstBank.id || ''));
        } else {
          setSelectedBankId('custom');
        }
      }

      const clients = db.clients || [];
      const found = clients.find((c: any) => c.id === params.id);

      if (found) {
        setClient(found);
        if (found.platform) {
          setSelectedPaymentMode(found.platform);
        }
        setFormData({
          name: found.name || '',
          companyName: found.companyName || '',
          email: found.email || '',
          mobile: found.mobile || '',
          country: found.country || '',
          website: found.website || '',
          platform: found.platform || '',
          taxId: found.taxId || '',
          address: found.address || '',
          city: found.city || '',
          state: found.state || '',
          pincode: found.pincode || '',
        });

        const personName = found.companyName || found.name;
        const clientProjects = (db.projects || []).filter(
          (p: any) =>
            p.client === found.name ||
            p.client === found.companyName ||
            p.client === personName
        );
        setProjects(clientProjects);
      } else {
        setClient(null);
      }
      setLoading(false);
    };
    fetchClient();
  }, [params.id]);

  const handleDelete = async () => {
    if (
      confirm(
        'Are you sure you want to delete this client record? This will permanently remove them from the Intelligence Matrix.'
      )
    ) {
      const { deleteClient } = await import('@/app/actions');
      const res = await deleteClient(params.id as string);
      if (res.success) {
        router.push('/clients');
      } else {
        alert('Failed to delete client record.');
      }
    }
  };

  useEffect(() => {
    if (!isEditing) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isEditing]);

  const handleSave = async () => {
    if (saving) return;
    setSaving(true);
    setSaveMessage(null);
    try {
      const { updateClient, getDb } = await import('@/app/actions');
      const result = await updateClient(params.id as string, formData);
      if (result.success) {
        const persisted = result.client || { ...client, ...formData };
        setIsEditing(false);
        setClient(persisted);
        setFormData({
          name: persisted.name || '',
          companyName: persisted.companyName || '',
          email: persisted.email || '',
          mobile: persisted.mobile || '',
          country: persisted.country || '',
          website: persisted.website || '',
          platform: persisted.platform || '',
          taxId: persisted.taxId || '',
          address: persisted.address || '',
          city: persisted.city || '',
          state: persisted.state || '',
          pincode: persisted.pincode || '',
        });
        setSaveMessage({ type: 'success', text: 'Client details saved to database.' });
        setTimeout(() => setSaveMessage(null), 4000);

        const db = await getDb();
        const personName = persisted.companyName || persisted.name;
        const clientProjects = (db.projects || []).filter(
          (p: any) =>
            p.client === persisted.name ||
            p.client === persisted.companyName ||
            p.client === personName
        );
        setProjects(clientProjects);
      } else {
        const errMsg = result.error || 'Failed to save changes. Please try again.';
        setSaveMessage({ type: 'error', text: errMsg });
        alert(errMsg);
      }
    } catch (err: any) {
      const errMsg = err?.message || 'Unexpected error while saving client details.';
      setSaveMessage({ type: 'error', text: errMsg });
      alert(errMsg);
    } finally {
      setSaving(false);
    }
  };

  const handleCancelEdit = () => {
    setSaveMessage(null);
    if (client) {
      setFormData({
        name: client.name || '',
        companyName: client.companyName || '',
        email: client.email || '',
        mobile: client.mobile || '',
        country: client.country || '',
        website: client.website || '',
        platform: client.platform || '',
        taxId: client.taxId || '',
        address: client.address || '',
        city: client.city || '',
        state: client.state || '',
        pincode: client.pincode || '',
      });
    }
    setIsEditing(false);
  };

  const getIntakeUrl = () => {
    const baseUrl = window.location.origin;
    return `${baseUrl}/projects/request?clientId=${client.id}&clientName=${encodeURIComponent(
      client.companyName || client.name
    )}`;
  };

  const handleCopyPortalLink = () => {
    navigator.clipboard.writeText(getIntakeUrl());
    setCopiedPortal(true);
    setTimeout(() => setCopiedPortal(false), 2000);
  };

  const handleSendIntake = () => {
    navigator.clipboard.writeText(getIntakeUrl());
    setCopiedIntakeBtn(true);
    setTimeout(() => setCopiedIntakeBtn(false), 2000);
  };

  const computedProjects = useMemo(() => {
    return projects.map((project, idx) => {
      const rowKey = String(project.id || idx);
      const paymentStatus = project.paymentStatus || 'Unpaid';
      const normStatus = paymentStatus.toLowerCase();
      const budget = parseFloat(project.revenue || '0') || 0;
      const isFullyPaid =
        normStatus === 'paid' ||
        normStatus === 'funds released' ||
        normStatus === 'escrow released';
      const paid =
        isFullyPaid && (parseFloat(project.paidAmount || '0') || 0) === 0
          ? budget
          : parseFloat(project.paidAmount || '0') || 0;
      const balance = Math.max(0, budget - paid);

      let paymentBadgeClass =
        'bg-red-500/10 border border-red-500/25 text-red-400';
      if (isFullyPaid) {
        paymentBadgeClass =
          'bg-emerald-500/10 border border-emerald-500/20 text-emerald-400';
      } else if (
        normStatus.includes('partial') ||
        normStatus.includes('secured') ||
        normStatus.includes('escrow') ||
        normStatus.includes('advance')
      ) {
        paymentBadgeClass =
          'bg-[#facc15]/10 border border-[#facc15]/20 text-[#facc15]';
      }

      const workStatus = project.status || 'Pending';
      const lowerStatus = workStatus.toLowerCase();
      let statusBadgeClass =
        'bg-[#facc15]/10 border border-[#facc15]/20 text-[#facc15]';
      if (
        lowerStatus.includes('completed') ||
        lowerStatus.includes('done') ||
        lowerStatus.includes('approved')
      ) {
        statusBadgeClass =
          'bg-emerald-500/10 border border-emerald-500/20 text-emerald-400';
      } else if (
        lowerStatus.includes('urgent') ||
        lowerStatus.includes('delay') ||
        lowerStatus.includes('expired') ||
        lowerStatus.includes('cancelled')
      ) {
        statusBadgeClass =
          'bg-red-500/10 border border-red-500/25 text-red-400';
      } else if (
        lowerStatus.includes('progress') ||
        lowerStatus.includes('active') ||
        lowerStatus.includes('brief') ||
        lowerStatus.includes('draft')
      ) {
        statusBadgeClass =
          'bg-blue-500/10 border border-blue-500/20 text-blue-400';
      }

      const invoiceAmount = balance > 0 ? balance : budget;

      return {
        ...project,
        rowKey,
        paymentStatus,
        budget,
        paid,
        balance,
        invoiceAmount,
        paymentBadgeClass,
        workStatus,
        statusBadgeClass,
      };
    });
  }, [projects]);

  const totalBudget = useMemo(
    () => computedProjects.reduce((sum, p) => sum + p.budget, 0),
    [computedProjects]
  );

  const activeProjectsCount = useMemo(
    () =>
      projects.filter(
        (p) =>
          p.status?.toLowerCase() !== 'completed' &&
          p.status?.toLowerCase() !== 'cancelled'
      ).length,
    [projects]
  );

  const selectedProjects = useMemo(
    () => computedProjects.filter((p) => selectedProjectIds.has(p.rowKey)),
    [computedProjects, selectedProjectIds]
  );

  const selectedTotal = useMemo(
    () => selectedProjects.reduce((sum, p) => sum + p.invoiceAmount, 0),
    [selectedProjects]
  );

  const allSelected =
    computedProjects.length > 0 && selectedProjects.length === computedProjects.length;
  const someSelected =
    selectedProjects.length > 0 && selectedProjects.length < computedProjects.length;

  const toggleProjectSelection = (rowKey: string) => {
    setSelectedProjectIds((prev) => {
      const next = new Set(prev);
      if (next.has(rowKey)) next.delete(rowKey);
      else next.add(rowKey);
      return next;
    });
  };

  const toggleSelectAll = () => {
    if (allSelected) {
      setSelectedProjectIds(new Set());
    } else {
      setSelectedProjectIds(new Set(computedProjects.map((p) => p.rowKey)));
    }
  };

  const savedBankAccounts = useMemo(
    () =>
      receivingAccounts.filter((a) =>
        String(a.type || '').toLowerCase().includes('bank')
      ),
    [receivingAccounts]
  );

  const savedGateways = useMemo(
    () =>
      receivingAccounts.filter(
        (a) => !String(a.type || '').toLowerCase().includes('bank')
      ),
    [receivingAccounts]
  );

  const activeBankAccount: BankAccountInfo | null = useMemo(() => {
    const modeLabel = selectedPaymentMode.trim() || undefined;
    if (selectedBankId === 'custom') {
      const hasAny =
        customBank.bankName.trim() ||
        customBank.holder.trim() ||
        customBank.value.trim() ||
        customBank.routing.trim();
      if (!hasAny && !modeLabel) return null;
      return {
        type: 'Bank Account',
        paymentMode: modeLabel,
        ...customBank,
      };
    }
    const found = savedBankAccounts.find((a) => String(a.id) === selectedBankId);
    if (!found) {
      return modeLabel ? { type: modeLabel, paymentMode: modeLabel } : null;
    }
    return {
      ...found,
      ...(modeLabel ? { paymentMode: modeLabel } : {}),
    };
  }, [selectedBankId, selectedPaymentMode, customBank, savedBankAccounts]);

  const handleSaveCustomBank = async () => {
    if (
      !customBank.bankName.trim() &&
      !customBank.value.trim() &&
      !customBank.holder.trim()
    ) {
      alert('Please enter at least a Bank Name or Account Number before saving.');
      return;
    }
    setSavingBankToSettings(true);
    try {
      const { saveReceivingBankAccount } = await import('@/app/actions');
      const res = await saveReceivingBankAccount({
        label: customBank.bankName.trim() || 'Bank Account',
        ...customBank,
      });
      if (res.success && res.account) {
        setReceivingAccounts((prev) => [res.account as BankAccountInfo, ...prev]);
        setSelectedBankId(String(res.account.id));
        setCustomBank({ bankName: '', holder: '', value: '', routing: '' });
      } else {
        alert(res.error || 'Failed to save bank account.');
      }
    } finally {
      setSavingBankToSettings(false);
    }
  };

  const buildSingleInvoiceUrl = (projectId: string, print: boolean = false) => {
    const search = new URLSearchParams();
    if (print) search.set('print', 'true');
    if (selectedPaymentMode.trim()) {
      search.set('paymentMode', selectedPaymentMode.trim());
    }
    if (selectedBankId === 'custom') {
      if (customBank.bankName.trim()) search.set('bankName', customBank.bankName.trim());
      if (customBank.holder.trim()) search.set('bankHolder', customBank.holder.trim());
      if (customBank.value.trim()) search.set('bankAccount', customBank.value.trim());
      if (customBank.routing.trim()) search.set('bankRouting', customBank.routing.trim());
    } else if (selectedBankId) {
      search.set('bankId', selectedBankId);
    }
    const qs = search.toString();
    return `/api/projects/${projectId}/invoice${qs ? `?${qs}` : ''}`;
  };

  const handleSendSingleInvoice = async () => {
    if (selectedProjects.length !== 1 || isSendingInvoice) return;
    setIsSendingInvoice(true);
    try {
      const { sendInvoice } = await import('@/app/actions');
      const bankArg =
        selectedBankId === 'custom'
          ? { ...customBank, paymentMode: selectedPaymentMode.trim() || undefined }
          : {
              bankName: activeBankAccount?.bankName,
              holder: activeBankAccount?.holder,
              value: activeBankAccount?.value,
              routing: activeBankAccount?.routing,
              paymentMode: selectedPaymentMode.trim() || activeBankAccount?.type,
            };
      const result = await sendInvoice(selectedProjects[0].id, bankArg);
      if (result.success) {
        setShowInvoiceModal(false);
      } else {
        alert(result.error || 'Failed to send invoice.');
      }
    } finally {
      setIsSendingInvoice(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-[#0b0c0e] flex items-center justify-center">
        <div className="w-8 h-8 border-4 border-[#facc15] border-t-transparent rounded-full animate-spin"></div>
      </div>
    );
  }

  if (!client) {
    return (
      <div className="min-h-screen bg-[#0b0c0e] flex flex-col items-center justify-center p-6 text-center">
        <h2 className="text-2xl font-bold text-white mb-4">Client Not Found</h2>
        <Link href="/clients" className="text-[#facc15] hover:underline text-sm">
          Return to Client Matrix
        </Link>
      </div>
    );
  }

  const formattedClientSince = client.createdAt
    ? new Date(client.createdAt).toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })
    : 'N/A';

  const taxLabel = getTaxIdLabel(formData.country);

  const normalizedWebsiteHref = formData.website
    ? formData.website.startsWith('http://') || formData.website.startsWith('https://')
      ? formData.website
      : `https://${formData.website}`
    : '';

  const fieldClass = `w-full rounded-xl pl-3.5 pr-9 py-2.5 text-xs sm:text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-0 transition ${
    isEditing
      ? 'bg-[#101216] border border-[#facc15]/40 focus:border-[#facc15]'
      : 'bg-[#101216]/70 border border-white/10 cursor-default'
  }`;

  const plainFieldClass = `w-full rounded-xl px-3.5 py-2.5 text-xs sm:text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-0 transition ${
    isEditing
      ? 'bg-[#101216] border border-[#facc15]/40 focus:border-[#facc15]'
      : 'bg-[#101216]/70 border border-white/10 cursor-default'
  }`;

  return (
    <div className="min-h-screen bg-[#0b0c0e] text-gray-200 antialiased selection:bg-[#facc15] selection:text-[#0b0c0e]">
      <div className="w-full px-4 sm:px-6 lg:px-8 pt-24 pb-16">
        <div className="w-full flex flex-col xl:flex-row gap-5 sm:gap-6 items-start">
          {/* LEFT COLUMN: Client Profile Summary */}
          <section
            className="w-full xl:w-[320px] shrink-0 space-y-5"
            data-purpose="client-profile-summary"
          >
            <div className="bg-[#14161b] border border-white/[0.06] rounded-2xl p-4 sm:p-5 space-y-5">
              {/* Identity Header */}
              <div className="flex items-center gap-4">
                <div className="w-12 h-12 sm:w-14 sm:h-14 rounded-xl bg-[#15171c] border border-white/10 flex items-center justify-center shrink-0 shadow-[0_0_40px_rgba(250,204,21,0.08)]">
                  <svg
                    className="w-6 h-6 sm:w-7 sm:h-7 text-[#facc15]"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    viewBox="0 0 24 24"
                  >
                    <path
                      d="M6 4h12l4 5-10 11L2 9l4-5z"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                    <path
                      d="M2 9h20M6 4l3 5 3-5 3 5 3-5M9 9l3 11 3-11"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </div>
                <div className="min-w-0">
                  <div className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/20 text-[10px] font-medium text-emerald-400 mb-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                    Active Client
                  </div>
                  <h1 className="text-lg sm:text-xl font-bold tracking-tight text-white leading-snug break-words">
                    {client.companyName || client.name}
                  </h1>
                  <p className="mt-0.5 text-xs text-gray-400 truncate">
                    {client.email || 'No email on file'}
                  </p>
                </div>
              </div>

              {/* Financial Summary */}
              <div className="grid grid-cols-2 gap-3 pt-1">
                <div className="bg-[#191c22] border border-white/[0.06] rounded-xl p-3.5">
                  <div className="text-[11px] font-medium text-gray-400">Total Budget</div>
                  <div className="mt-1 text-lg font-bold text-white font-mono">
                    ${totalBudget.toLocaleString(undefined, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
                  </div>
                </div>
                <div className="bg-[#191c22] border border-white/[0.06] rounded-xl p-3.5">
                  <div className="text-[11px] font-medium text-gray-400">Active Projects</div>
                  <div className="mt-1 text-lg font-bold text-[#facc15] font-mono">
                    {activeProjectsCount}
                  </div>
                </div>
              </div>

              {/* Client Details */}
              <div className="pt-3 border-t border-white/5 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-gray-400">Source</span>
                  <span className="px-2 py-0.5 rounded-md bg-[#1a1d24] border border-white/10 text-[11px] font-medium text-gray-200">
                    {client.platform || 'Direct Referral'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-gray-400">Client Since</span>
                  <span className="font-medium text-gray-200">{formattedClientSince}</span>
                </div>
              </div>

              {/* Copy Intake Portal Link */}
              <button
                type="button"
                onClick={handleCopyPortalLink}
                className={`w-full border transition rounded-xl py-2.5 px-4 flex items-center justify-center gap-2 text-xs font-medium ${
                  copiedPortal
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
                    : 'bg-[#191c22] border-white/[0.06] hover:bg-[#1a1d24] hover:border-white/15 text-gray-200'
                }`}
              >
                {copiedPortal ? (
                  <svg
                    className="w-4 h-4 text-emerald-400"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    viewBox="0 0 24 24"
                  >
                    <path d="M5 13l4 4L19 7" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                ) : (
                  <svg
                    className="w-4 h-4 text-gray-400"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    viewBox="0 0 24 24"
                  >
                    <path
                      d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                )}
                <span>{copiedPortal ? 'Link Copied' : 'Copy Intake Portal Link'}</span>
              </button>
            </div>
          </section>

          {/* RIGHT COLUMN: Overview & Designs/Payments */}
          <section
            className="flex-1 w-full bg-[#14161b] border border-white/[0.06] rounded-2xl overflow-hidden flex flex-col"
            data-purpose="designs-and-payments-panel"
          >
            {/* Card Top Header: Tabs & Actions */}
            <div className="px-4 sm:px-6 pt-4 pb-0 border-b border-white/5 flex flex-wrap items-center justify-between gap-3 sm:gap-4">
              <div className="flex items-center gap-5 sm:gap-7">
                <button
                  type="button"
                  disabled={isEditing}
                  onClick={() => {
                    if (!isEditing) setActiveTab('profile');
                  }}
                  className={`pb-3.5 text-xs transition whitespace-nowrap border-b-2 ${
                    isEditing ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'
                  } ${
                    activeTab === 'profile'
                      ? 'font-semibold text-[#facc15] border-[#facc15]'
                      : 'font-medium text-gray-400 hover:text-gray-200 border-transparent'
                  }`}
                >
                  Overview
                </button>
                <button
                  type="button"
                  disabled={isEditing}
                  onClick={() => {
                    if (!isEditing) setActiveTab('projects');
                  }}
                  className={`pb-3.5 text-xs transition whitespace-nowrap border-b-2 ${
                    isEditing ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'
                  } ${
                    activeTab === 'projects'
                      ? 'font-semibold text-[#facc15] border-[#facc15]'
                      : 'font-medium text-gray-400 hover:text-gray-200 border-transparent'
                  }`}
                >
                  Designs &amp; Payments
                </button>
              </div>

              <div className="flex items-center gap-2 pb-3">
                {activeTab === 'profile' && (
                  isEditing ? (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={handleCancelEdit}
                        disabled={saving}
                        className="px-3 py-2 rounded-lg bg-[#15171c] hover:bg-[#1a1d24] border border-white/10 text-gray-300 font-medium text-xs transition whitespace-nowrap disabled:opacity-50"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={handleSave}
                        disabled={saving}
                        className="px-3.5 py-2 rounded-lg bg-[#facc15] hover:bg-amber-300 text-[#0b0c0e] font-semibold text-xs transition shadow-sm whitespace-nowrap disabled:opacity-60"
                      >
                        {saving ? 'Saving...' : 'Save Changes'}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => {
                        setSaveMessage(null);
                        setIsEditing(true);
                      }}
                      title="Edit client details"
                      className="px-3 py-2 rounded-lg bg-[#15171c] hover:bg-[#1a1d24] border border-white/10 text-gray-200 font-medium text-xs flex items-center gap-1.5 transition whitespace-nowrap"
                    >
                      <svg
                        className="w-3.5 h-3.5 text-[#facc15]"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        viewBox="0 0 24 24"
                      >
                        <path
                          d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        />
                      </svg>
                      <span>Edit</span>
                    </button>
                  )
                )}

                <button
                  type="button"
                  onClick={handleSendIntake}
                  className={`px-3 sm:px-3.5 py-2 rounded-lg font-semibold text-xs flex items-center gap-1.5 transition shadow-sm whitespace-nowrap ${
                    copiedIntakeBtn
                      ? 'bg-emerald-500/20 border border-emerald-500/40 text-emerald-400'
                      : 'bg-[#facc15] hover:bg-amber-300 text-[#0b0c0e]'
                  }`}
                >
                  {copiedIntakeBtn ? (
                    <svg
                      className="w-3.5 h-3.5"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      viewBox="0 0 24 24"
                    >
                      <path d="M5 13l4 4L19 7" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  ) : (
                    <svg
                      className="w-3.5 h-3.5"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      viewBox="0 0 24 24"
                    >
                      <path
                        d="M8.684 13.342C8.886 12.938 9 12.482 9 12c0-.482-.114-.938-.316-1.342m0 2.684a3 3 0 110-2.684m0 2.684l6.632 3.316m-6.632-6l6.632-3.316m0 0a3 3 0 105.367-2.684 3 3 0 00-5.367 2.684zm0 9.316a3 3 0 105.368 2.684 3 3 0 00-5.368-2.684z"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  )}
                  <span>{copiedIntakeBtn ? 'Copied' : 'Send Intake'}</span>
                </button>

                <button
                  type="button"
                  onClick={handleDelete}
                  title="Delete Client"
                  className="w-8 h-8 rounded-lg bg-[#15171c] border border-white/10 text-gray-400 hover:text-red-400 hover:border-red-500/30 hover:bg-red-500/10 flex items-center justify-center transition shrink-0"
                >
                  <svg
                    className="w-4 h-4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    viewBox="0 0 24 24"
                  >
                    <path
                      d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
              </div>
            </div>

            {activeTab === 'profile' ? (
              /* TAB 1: OVERVIEW */
              <div className="flex-1 flex flex-col">
                <div className="p-4 sm:p-6 space-y-6">
                  {saveMessage && (
                    <div
                      className={`px-4 py-2.5 rounded-xl border text-xs font-medium flex items-center justify-between gap-2 ${
                        saveMessage.type === 'success'
                          ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
                          : 'bg-red-500/10 border-red-500/30 text-red-400'
                      }`}
                    >
                      <span>{saveMessage.text}</span>
                      <button
                        type="button"
                        onClick={() => setSaveMessage(null)}
                        className="text-current/70 hover:text-current text-[11px]"
                      >
                        Dismiss
                      </button>
                    </div>
                  )}
                  {/* Section 1: Contact & Brand */}
                  <div className="space-y-4">
                    <div>
                      <h2 className="text-sm font-semibold text-white">Contact &amp; Brand</h2>
                      <p className="mt-0.5 text-xs text-gray-400">
                        Primary contact person and business channels.
                      </p>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      {/* Customer Name */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-customer-name"
                        >
                          Customer Name
                        </label>
                        <div className="relative">
                          <input
                            id="overview-customer-name"
                            type="text"
                            readOnly={!isEditing}
                            value={formData.name}
                            onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                            placeholder="Enter customer name"
                            className={fieldClass}
                          />
                          <svg
                            className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            viewBox="0 0 24 24"
                          >
                            <path
                              d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </div>
                      </div>

                      {/* Company Name */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-company-name"
                        >
                          Company Name
                        </label>
                        <div className="relative">
                          <input
                            id="overview-company-name"
                            type="text"
                            readOnly={!isEditing}
                            value={formData.companyName}
                            onChange={(e) =>
                              setFormData({ ...formData, companyName: e.target.value })
                            }
                            placeholder="Enter company name"
                            className={fieldClass}
                          />
                          <svg
                            className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            viewBox="0 0 24 24"
                          >
                            <path
                              d="M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </div>
                      </div>

                      {/* Brand Website */}
                      <div className="space-y-1.5 sm:col-span-2">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-website"
                        >
                          Brand Website
                        </label>
                        <div className="relative">
                          <input
                            id="overview-website"
                            type="url"
                            readOnly={!isEditing}
                            value={formData.website}
                            onChange={(e) =>
                              setFormData({ ...formData, website: e.target.value })
                            }
                            placeholder="https://example.com"
                            className={`w-full rounded-xl pl-3.5 pr-10 py-2.5 text-xs sm:text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-0 transition ${
                              isEditing
                                ? 'bg-[#101216] border border-[#facc15]/40 focus:border-[#facc15]'
                                : 'bg-[#101216]/70 border border-white/10 cursor-default'
                            }`}
                          />
                          {normalizedWebsiteHref ? (
                            <a
                              aria-label="Visit website"
                              href={normalizedWebsiteHref}
                              rel="noopener noreferrer"
                              target="_blank"
                              title="Open website"
                              className="w-7 h-7 rounded-lg hover:bg-white/5 text-gray-400 hover:text-[#facc15] flex items-center justify-center absolute right-2 top-1/2 -translate-y-1/2 transition"
                            >
                              <svg
                                className="w-4 h-4"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.7"
                                viewBox="0 0 24 24"
                              >
                                <path
                                  d="M21 12a9 9 0 01-9 9m9-9a9 9 0 00-9-9m9 9H3m9 9a9 9 0 01-9-9m9 9c1.657 0 3-4.03 3-9s-1.343-9-3-9m0 18c-1.657 0-3-4.03-3-9s1.343-9 3-9m-9 9a9 9 0 019-9"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                />
                              </svg>
                            </a>
                          ) : (
                            <svg
                              className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.7"
                              viewBox="0 0 24 24"
                            >
                              <path
                                d="M21 12a9 9 0 01-9 9m9-9a9 9 0 00-9-9m9 9H3m9 9a9 9 0 01-9-9m9 9c1.657 0 3-4.03 3-9s-1.343-9-3-9m0 18c-1.657 0-3-4.03-3-9s1.343-9 3-9m-9 9a9 9 0 019-9"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            </svg>
                          )}
                        </div>
                      </div>

                      {/* Email Address */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-email"
                        >
                          Email Address
                        </label>
                        <div className="relative">
                          <input
                            id="overview-email"
                            type="email"
                            readOnly={!isEditing}
                            value={formData.email}
                            onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                            placeholder="Enter email address"
                            className={fieldClass}
                          />
                          <svg
                            className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            viewBox="0 0 24 24"
                          >
                            <path
                              d="M3 8l7.89 5.26a2 2 0 002.22 0L21 8M5 19h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </div>
                      </div>

                      {/* Mobile Number */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-phone"
                        >
                          Mobile Number
                        </label>
                        <div className="relative">
                          <input
                            id="overview-phone"
                            type="tel"
                            readOnly={!isEditing}
                            value={formData.mobile}
                            onChange={(e) => setFormData({ ...formData, mobile: e.target.value })}
                            placeholder="Enter mobile number"
                            className={`${fieldClass} font-mono`}
                          />
                          <svg
                            className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            viewBox="0 0 24 24"
                          >
                            <path
                              d="M12 18h.01M8 21h8a2 2 0 002-2V5a2 2 0 00-2-2H8a2 2 0 00-2 2v14a2 2 0 002 2z"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </div>
                      </div>

                      {/* Platform / Source */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-source"
                        >
                          Platform / Source
                        </label>
                        <div className="relative">
                          {isEditing ? (
                            <select
                              id="overview-source"
                              value={formData.platform}
                              onChange={(e) =>
                                setFormData({ ...formData, platform: e.target.value })
                              }
                              className={`${fieldClass} appearance-none`}
                            >
                              <option value="Direct Referral">Direct Referral</option>
                              <option value="Upwork">Upwork</option>
                              <option value="LinkedIn">LinkedIn</option>
                              <option value="Instagram">Instagram</option>
                              <option value="Fiverr">Fiverr</option>
                            </select>
                          ) : (
                            <input
                              id="overview-source"
                              type="text"
                              readOnly
                              value={formData.platform || 'Direct Referral'}
                              className={fieldClass}
                            />
                          )}
                          <svg
                            className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            viewBox="0 0 24 24"
                          >
                            <path
                              d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </div>
                      </div>

                      {/* Country */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-country"
                        >
                          Country
                        </label>
                        {isEditing ? (
                          <CountrySearch
                            name="country"
                            defaultValue={formData.country}
                            required
                            onChange={(val) => setFormData((prev) => ({ ...prev, country: val }))}
                          />
                        ) : (
                          <div className="relative">
                            <input
                              id="overview-country"
                              type="text"
                              readOnly
                              value={formData.country || 'Global'}
                              className={fieldClass}
                            />
                            <svg
                              className="w-4 h-4 text-gray-500 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.7"
                              viewBox="0 0 24 24"
                            >
                              <path
                                d="M3.055 11H5a2 2 0 012 2v1a2 2 0 002 2 2 2 0 012 2v2.945M8 3.935V5.5A2.5 2.5 0 0010.5 8h.5a2 2 0 012 2 2 2 0 104 0 2 2 0 012-2h1.064M15 20.488V18a2 2 0 012-2h3.064M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            </svg>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="border-t border-white/5" />

                  {/* Section 2: Billing & Address */}
                  <div className="space-y-4">
                    <div>
                      <h2 className="text-sm font-semibold text-white">Billing &amp; Address</h2>
                      <p className="mt-0.5 text-xs text-gray-400">
                        Tax registration and invoicing address details.
                      </p>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                      {/* Tax ID / TVA / BTW */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-vat"
                        >
                          {taxLabel}
                        </label>
                        <input
                          id="overview-vat"
                          type="text"
                          readOnly={!isEditing}
                          value={formData.taxId}
                          onChange={(e) => setFormData({ ...formData, taxId: e.target.value })}
                          placeholder={`Enter ${taxLabel}`}
                          className={`${plainFieldClass} font-mono`}
                        />
                      </div>

                      {/* Street Address */}
                      <div className="space-y-1.5 sm:col-span-2">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-address"
                        >
                          Street Address
                        </label>
                        <input
                          id="overview-address"
                          type="text"
                          readOnly={!isEditing}
                          value={formData.address}
                          onChange={(e) => setFormData({ ...formData, address: e.target.value })}
                          placeholder="Enter street address"
                          className={plainFieldClass}
                        />
                      </div>

                      {/* City */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-city"
                        >
                          City
                        </label>
                        <input
                          id="overview-city"
                          type="text"
                          readOnly={!isEditing}
                          value={formData.city}
                          onChange={(e) => setFormData({ ...formData, city: e.target.value })}
                          placeholder="Enter city"
                          className={plainFieldClass}
                        />
                      </div>

                      {/* State / Province */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-state"
                        >
                          State / Province
                        </label>
                        <input
                          id="overview-state"
                          type="text"
                          readOnly={!isEditing}
                          value={formData.state}
                          onChange={(e) => setFormData({ ...formData, state: e.target.value })}
                          placeholder="Enter state"
                          className={plainFieldClass}
                        />
                      </div>

                      {/* Zip Code */}
                      <div className="space-y-1.5">
                        <label
                          className="block text-xs font-medium text-gray-400"
                          htmlFor="overview-zip"
                        >
                          Zip Code
                        </label>
                        <input
                          id="overview-zip"
                          type="text"
                          readOnly={!isEditing}
                          value={formData.pincode}
                          onChange={(e) => setFormData({ ...formData, pincode: e.target.value })}
                          placeholder="Enter zip code"
                          className={`${plainFieldClass} font-mono`}
                        />
                      </div>
                    </div>
                  </div>
                </div>

                {/* Edit Mode Action Bar */}
                {isEditing && (
                  <div className="mt-auto px-4 sm:px-6 py-4 bg-[#101216]/90 border-t border-white/10 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <p className="text-xs text-gray-400">
                      Editing client details. Save to update records.
                    </p>
                    <div className="flex items-center gap-2.5 w-full sm:w-auto">
                      <button
                        type="button"
                        onClick={handleCancelEdit}
                        className="flex-1 sm:flex-initial px-3.5 py-2 rounded-lg bg-[#1a1d24] hover:bg-[#242832] border border-white/10 text-xs font-medium text-gray-300 transition"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={handleSave}
                        className="flex-1 sm:flex-initial px-4 py-2 rounded-lg bg-[#facc15] hover:bg-amber-300 text-[#0b0c0e] font-semibold text-xs transition shadow-sm disabled:opacity-60"
                      >
                        {saving ? 'Saving...' : 'Save Changes'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* TAB 2: DESIGNS & PAYMENTS */
              <div className="flex-1 flex flex-col">
                {/* Section Title & Summary */}
                <div className="px-4 sm:px-6 py-4 sm:py-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-4">
                  <div>
                    <h2 className="text-sm font-semibold text-white">Project History</h2>
                    <p className="mt-0.5 text-xs text-gray-400">
                      Select projects below to include them in a new invoice.
                    </p>
                  </div>

                  <div className="bg-[#191c22] border border-white/[0.06] rounded-xl px-4 py-2 flex items-center justify-between sm:justify-start gap-5 w-full sm:w-auto">
                    <div>
                      <div className="text-[11px] text-gray-400">Projects</div>
                      <div className="text-sm font-bold text-white font-mono">
                        {projects.length}
                      </div>
                    </div>
                    <div className="w-px h-6 bg-white/10" />
                    <div>
                      <div className="text-[11px] text-gray-400">Total Value</div>
                      <div className="text-sm font-bold text-[#facc15] font-mono">
                        ${totalBudget.toLocaleString(undefined, {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </div>
                    </div>
                  </div>
                </div>

                {computedProjects.length === 0 ? (
                  <div className="px-4 sm:px-6 pb-6 flex-1 flex">
                    <div className="w-full text-center py-16 bg-[#101216]/70 rounded-xl border border-white/5 flex flex-col items-center justify-center min-h-[260px]">
                      <span className="material-symbols-outlined text-4xl text-white/10 mb-3 block">
                        folder_open
                      </span>
                      <p className="text-xs font-semibold text-gray-300">No Projects Registered</p>
                      <p className="text-xs text-gray-500 mt-1 max-w-xs">
                        This client does not have any design assignments logged yet.
                      </p>
                    </div>
                  </div>
                ) : (
                  <>
                    {/* Mobile Project Cards */}
                    <div className="md:hidden px-4 pb-4 space-y-3">
                      <div className="flex items-center justify-between pb-1 border-b border-white/10">
                        <label
                          onClick={toggleSelectAll}
                          className="inline-flex items-center gap-2.5 text-xs font-medium text-gray-300 cursor-pointer"
                        >
                          <NoirCheckbox
                            checked={allSelected}
                            indeterminate={someSelected}
                            onChange={toggleSelectAll}
                            ariaLabel="Select all projects"
                          />
                          <span>Select All Projects</span>
                        </label>
                        <span className="text-[11px] text-gray-400">Tap a card to toggle</span>
                      </div>

                      {computedProjects.map((project) => {
                        const isSelected = selectedProjectIds.has(project.rowKey);
                        return (
                          <div
                            key={project.rowKey}
                            onClick={() => toggleProjectSelection(project.rowKey)}
                            className={`rounded-xl p-3.5 space-y-3 cursor-pointer transition ${
                              isSelected
                                ? 'border border-[#facc15]/25 bg-[#facc15]/[0.03]'
                                : 'bg-[#191c22] border border-white/[0.06]'
                            }`}
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="flex items-center gap-3 min-w-0">
                                <NoirCheckbox
                                  checked={isSelected}
                                  onChange={() => toggleProjectSelection(project.rowKey)}
                                  ariaLabel={`Select ${project.title}`}
                                />
                                <div className="min-w-0">
                                  <Link
                                    href={`/projects/${project.id}`}
                                    onClick={(e) => e.stopPropagation()}
                                    className="text-sm font-semibold text-white hover:text-[#facc15] truncate block transition-colors"
                                  >
                                    {project.title}
                                  </Link>
                                  <div className="text-[11px] text-gray-400 font-mono">
                                    {project.createdAt
                                      ? new Date(project.createdAt).toLocaleDateString()
                                      : '--/--/----'}
                                  </div>
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <span
                                  className={`inline-flex items-center whitespace-nowrap px-2 py-0.5 rounded-full text-[10px] font-medium ${project.statusBadgeClass}`}
                                >
                                  {project.workStatus}
                                </span>
                                <span
                                  className={`inline-flex items-center whitespace-nowrap px-2 py-0.5 rounded-full text-[10px] font-medium ${project.paymentBadgeClass}`}
                                >
                                  {project.paymentStatus}
                                </span>
                              </div>
                            </div>

                            <div className="grid grid-cols-3 gap-2 pt-2 border-t border-white/5 text-xs">
                              <div>
                                <div className="text-[10px] text-gray-400">Budget</div>
                                <div className="font-mono font-medium text-gray-200">
                                  ${project.budget.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </div>
                              </div>
                              <div>
                                <div className="text-[10px] text-gray-400">Paid</div>
                                <div className="font-mono font-medium text-emerald-400">
                                  ${project.paid.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </div>
                              </div>
                              <div className="text-right">
                                <div className="text-[10px] text-gray-400">Balance</div>
                                <div className="font-mono font-semibold text-[#facc15]">
                                  ${project.balance.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </div>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {/* Desktop Projects Ledger Table */}
                    <div className="hidden md:block px-6 pb-4 overflow-x-auto">
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-white/10 text-[11px] font-semibold text-gray-400">
                            <th className="py-3 pr-3 w-10">
                              <NoirCheckbox
                                checked={allSelected}
                                indeterminate={someSelected}
                                onChange={toggleSelectAll}
                                ariaLabel="Select all projects"
                              />
                            </th>
                            <th className="py-3 pr-4">Project</th>
                            <th className="py-3 px-4">Date</th>
                            <th className="py-3 px-4">Priority</th>
                            <th className="py-3 px-4 text-right">Budget</th>
                            <th className="py-3 px-4 text-right">Paid</th>
                            <th className="py-3 px-4 text-right">Balance</th>
                            <th className="py-3 pl-4 text-right">Payment</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-white/5 text-xs">
                          {computedProjects.map((project) => {
                            const isSelected = selectedProjectIds.has(project.rowKey);
                            return (
                              <tr
                                key={project.rowKey}
                                onClick={() => toggleProjectSelection(project.rowKey)}
                                className={`hover:bg-white/[0.02] transition cursor-pointer ${
                                  isSelected ? 'bg-[#facc15]/[0.03]' : ''
                                }`}
                              >
                                <td className="py-3.5 pr-3">
                                  <NoirCheckbox
                                    checked={isSelected}
                                    onChange={() => toggleProjectSelection(project.rowKey)}
                                    ariaLabel={`Select ${project.title}`}
                                  />
                                </td>
                                <td className="py-3.5 pr-4 font-semibold text-white">
                                  <Link
                                    href={`/projects/${project.id}`}
                                    onClick={(e) => e.stopPropagation()}
                                    className="hover:text-[#facc15] transition-colors"
                                  >
                                    {project.title}
                                  </Link>
                                </td>
                                <td className="py-3.5 px-4 text-gray-400 font-mono text-[11px]">
                                  {project.createdAt
                                    ? new Date(project.createdAt).toLocaleDateString()
                                    : '--/--/----'}
                                </td>
                                <td className="py-3.5 px-4">
                                  <span
                                    className={`inline-flex items-center whitespace-nowrap px-2.5 py-0.5 rounded-full text-[11px] font-medium ${project.statusBadgeClass}`}
                                  >
                                    {project.workStatus}
                                  </span>
                                </td>
                                <td className="py-3.5 px-4 text-right font-mono font-medium text-gray-200">
                                  ${project.budget.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </td>
                                <td className="py-3.5 px-4 text-right font-mono font-medium text-emerald-400">
                                  ${project.paid.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </td>
                                <td className="py-3.5 px-4 text-right font-mono font-semibold text-[#facc15]">
                                  ${project.balance.toLocaleString(undefined, {
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                  })}
                                </td>
                                <td className="py-3.5 pl-4 text-right">
                                  <span
                                    className={`inline-flex items-center whitespace-nowrap px-2.5 py-0.5 rounded-full text-[11px] font-medium ${project.paymentBadgeClass}`}
                                  >
                                    {project.paymentStatus}
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}

                {/* Invoice Selection Action Bar */}
                <div
                  className="mt-auto px-4 sm:px-6 py-4 bg-[#101216]/90 border-t border-white/10 flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-4"
                  data-purpose="invoice-selection-bar"
                >
                  <div className="flex items-center gap-2.5 text-xs text-gray-300">
                    <span className="w-2 h-2 rounded-full bg-[#facc15] shrink-0" />
                    <span className="font-semibold text-white">
                      {selectedProjects.length}{' '}
                      {selectedProjects.length === 1 ? 'Project' : 'Projects'} Selected
                    </span>
                    <span className="text-gray-600">·</span>
                    <span>
                      Total:{' '}
                      <strong className="text-[#facc15] font-mono">
                        ${selectedTotal.toLocaleString(undefined, {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </strong>
                    </span>
                  </div>

                  <div className="flex items-center gap-2.5 w-full sm:w-auto">
                    <button
                      type="button"
                      onClick={() => setSelectedProjectIds(new Set())}
                      className="flex-1 sm:flex-initial justify-center px-3.5 py-2 rounded-lg bg-[#1a1d24] hover:bg-[#242832] border border-white/10 text-xs font-medium text-gray-300 transition whitespace-nowrap"
                    >
                      Clear Selection
                    </button>
                    <button
                      type="button"
                      disabled={selectedProjects.length === 0}
                      onClick={() => {
                        const prefs = extractProjectPaymentPrefs(selectedProjects[0]);
                        const allowedModes = new Set([
                          'Direct Bank Transfer',
                          'Fiverr',
                          'Upwork',
                          'Direct Referral',
                          ...savedGateways.map((gw) =>
                            [gw.type, gw.value ? `(${gw.value})` : ''].filter(Boolean).join(' ')
                          ),
                        ]);
                        if (prefs.paymentMode && allowedModes.has(prefs.paymentMode)) {
                          setSelectedPaymentMode(prefs.paymentMode);
                        } else {
                          setSelectedPaymentMode('Direct Bank Transfer');
                        }
                        if (
                          prefs.receivingBankId &&
                          savedBankAccounts.some(
                            (acc) => String(acc.id) === prefs.receivingBankId
                          )
                        ) {
                          setSelectedBankId(prefs.receivingBankId);
                        }
                        setCombinedInvoiceNo(`INV-${Date.now().toString().slice(-6)}`);
                        setShowInvoiceModal(true);
                      }}
                      className={`flex-1 sm:flex-initial justify-center px-4 py-2 rounded-lg bg-[#facc15] hover:bg-amber-300 text-[#0b0c0e] font-semibold text-xs flex items-center gap-2 transition shadow-sm whitespace-nowrap ${
                        selectedProjects.length === 0
                          ? 'opacity-40 cursor-not-allowed'
                          : ''
                      }`}
                    >
                      <svg
                        className="w-3.5 h-3.5 shrink-0"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        viewBox="0 0 24 24"
                      >
                        <path
                          d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        />
                      </svg>
                      <span>Generate Invoice ({selectedProjects.length})</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Invoice Preview Modal */}
      {showInvoiceModal && selectedProjects.length > 0 && (
        <div className="fixed inset-0 z-[600] flex items-center justify-center p-2 sm:p-4">
          <div
            className="absolute inset-0 bg-black/85 backdrop-blur-sm"
            onClick={() => setShowInvoiceModal(false)}
          />
          <div className="relative w-full max-w-4xl h-[90vh] bg-[#14161b] border border-white/10 rounded-2xl overflow-hidden shadow-2xl flex flex-col">
            <div className="p-4 sm:p-5 border-b border-white/10 flex justify-between items-center bg-[#101216] shrink-0 gap-3">
              <div className="min-w-0">
                <h3 className="text-sm sm:text-base font-bold text-white truncate">
                  Invoice Preview
                </h3>
                <p className="text-xs text-gray-400 truncate">
                  {selectedProjects.length === 1
                    ? selectedProjects[0].title
                    : `${selectedProjects.length} selected projects · $${selectedTotal.toFixed(2)}`}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    if (selectedProjects.length === 1) {
                      window.open(buildSingleInvoiceUrl(selectedProjects[0].id, true), '_blank');
                    } else {
                      combinedInvoiceIframeRef.current?.contentWindow?.print();
                    }
                  }}
                  className="px-3.5 py-2 rounded-lg bg-[#1a1d24] hover:bg-[#242832] border border-white/10 text-xs font-medium text-gray-200 transition"
                >
                  Print / Download
                </button>
                {selectedProjects.length === 1 && (
                  <button
                    type="button"
                    disabled={isSendingInvoice}
                    onClick={handleSendSingleInvoice}
                    className="px-4 py-2 rounded-lg bg-[#facc15] hover:bg-amber-300 text-[#0b0c0e] font-semibold text-xs transition disabled:opacity-50"
                  >
                    {isSendingInvoice ? 'Sending...' : 'Send Invoice'}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setShowInvoiceModal(false)}
                  aria-label="Close invoice preview"
                  className="w-8 h-8 rounded-lg bg-white/5 text-gray-400 hover:text-white hover:bg-white/10 flex items-center justify-center transition"
                >
                  <svg
                    className="w-4 h-4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    viewBox="0 0 24 24"
                  >
                    <path d="M6 18L18 6M6 6l12 12" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>
              </div>
            </div>

            {/* Payment Mode & Receiving Bank Account Selector */}
            <div className="px-4 sm:px-5 py-3 border-b border-white/10 bg-[#14161b] flex flex-col gap-2.5 shrink-0">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label
                    htmlFor="invoice-payment-mode-select"
                    className="block text-[11px] font-medium text-gray-400"
                  >
                    Payment Mode Received Through
                  </label>
                  <select
                    id="invoice-payment-mode-select"
                    value={selectedPaymentMode}
                    onChange={(e) => setSelectedPaymentMode(e.target.value)}
                    className="w-full bg-[#101216] border border-white/10 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-[#facc15]/50"
                  >
                    <option value="Direct Bank Transfer">Direct Bank Transfer</option>
                    <option value="Fiverr">Fiverr</option>
                    <option value="Upwork">Upwork</option>
                    <option value="Direct Referral">Direct Referral</option>
                    {savedGateways.map((gw) => {
                      const gwText = [gw.type, gw.value ? `(${gw.value})` : '']
                        .filter(Boolean)
                        .join(' ');
                      return (
                        <option key={String(gw.id)} value={gwText}>
                          {gwText}
                        </option>
                      );
                    })}
                  </select>
                </div>

                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <label
                      htmlFor="invoice-bank-select"
                      className="block text-[11px] font-medium text-gray-400"
                    >
                      Bank Account Where Funds Received
                    </label>
                    <Link
                      href="/settings"
                      className="text-[10px] text-[#facc15] hover:underline"
                    >
                      Manage in Settings
                    </Link>
                  </div>
                  <select
                    id="invoice-bank-select"
                    value={selectedBankId}
                    onChange={(e) => setSelectedBankId(e.target.value)}
                    className="w-full bg-[#101216] border border-white/10 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-[#facc15]/50"
                  >
                    {savedBankAccounts.map((acc) => (
                      <option key={String(acc.id)} value={String(acc.id)}>
                        {[acc.label || acc.bankName || acc.type, acc.value || acc.holder]
                          .filter(Boolean)
                          .join(' — ')}
                      </option>
                    ))}
                    <option value="custom">+ Enter / Add Bank Account</option>
                  </select>
                </div>
              </div>

              {selectedBankId === 'custom' && (
                <div className="grid grid-cols-1 sm:grid-cols-5 gap-2">
                  <input
                    type="text"
                    value={customBank.bankName}
                    onChange={(e) => setCustomBank({ ...customBank, bankName: e.target.value })}
                    placeholder="Bank Name (e.g. HDFC)"
                    className="bg-[#101216] border border-white/10 rounded-lg px-2.5 py-1.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#facc15]/50"
                  />
                  <input
                    type="text"
                    value={customBank.holder}
                    onChange={(e) => setCustomBank({ ...customBank, holder: e.target.value })}
                    placeholder="Account Holder"
                    className="bg-[#101216] border border-white/10 rounded-lg px-2.5 py-1.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-[#facc15]/50"
                  />
                  <input
                    type="text"
                    value={customBank.value}
                    onChange={(e) => setCustomBank({ ...customBank, value: e.target.value })}
                    placeholder="Account Number"
                    className="bg-[#101216] border border-white/10 rounded-lg px-2.5 py-1.5 text-xs font-mono text-white placeholder-gray-500 focus:outline-none focus:border-[#facc15]/50"
                  />
                  <input
                    type="text"
                    value={customBank.routing}
                    onChange={(e) => setCustomBank({ ...customBank, routing: e.target.value })}
                    placeholder="IFSC / SWIFT / Routing"
                    className="bg-[#101216] border border-white/10 rounded-lg px-2.5 py-1.5 text-xs font-mono text-white placeholder-gray-500 focus:outline-none focus:border-[#facc15]/50"
                  />
                  <button
                    type="button"
                    disabled={savingBankToSettings}
                    onClick={handleSaveCustomBank}
                    className="px-3 py-1.5 rounded-lg bg-[#facc15]/15 hover:bg-[#facc15]/25 border border-[#facc15]/30 text-[#facc15] font-semibold text-xs transition whitespace-nowrap disabled:opacity-50"
                  >
                    {savingBankToSettings ? 'Saving...' : 'Save Bank'}
                  </button>
                </div>
              )}
            </div>

            <div className="flex-1 overflow-hidden bg-white relative">
              {selectedProjects.length === 1 ? (
                <iframe
                  src={buildSingleInvoiceUrl(selectedProjects[0].id, false)}
                  className="w-full h-full border-none absolute inset-0"
                  title="Invoice Preview"
                />
              ) : (
                <iframe
                  ref={combinedInvoiceIframeRef}
                  srcDoc={renderInvoiceHtml({
                    projects: selectedProjects,
                    client,
                    orgSettings: sellerOrgSettings,
                    bankAccount: activeBankAccount,
                    invoiceNo: combinedInvoiceNo,
                  })}
                  className="w-full h-full border-none absolute inset-0"
                  title="Combined Invoice Preview"
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
