"use client";
export const dynamic = 'force-dynamic';
import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { useAuth } from '@/components/AuthProvider';
import {
  saveSettings,
  getDb,
  getMySettings,
  getDesignerDb,
  getPointsLedger,
  getMyEscrows,
  uploadProfileImage
} from '@/app/actions';
import AuthGuard from '@/components/AuthGuard';
import { CountrySearch } from '@/components/CountrySearch';
import { GLOBAL_CURRENCIES } from '@/lib/config';
import { getTaxIdLabel } from '@/lib/tax';

const resizeImage = (file: File, maxWidth: number, maxHeight: number): Promise<Blob> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.readAsDataURL(file);
    reader.onload = (event) => {
      const img = new Image();
      img.src = event.target?.result as string;
      img.onload = () => {
        const canvas = document.createElement('canvas');
        let width = img.width;
        let height = img.height;

        if (width > height) {
          if (width > maxWidth) {
            height *= maxWidth / width;
            width = maxWidth;
          }
        } else {
          if (height > maxHeight) {
            width *= maxHeight / height;
            height = maxHeight;
          }
        }

        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx?.drawImage(img, 0, 0, width, height);

        canvas.toBlob((blob) => {
          if (blob) {
            resolve(blob);
          } else {
            reject(new Error('Canvas to Blob failed'));
          }
        }, 'image/jpeg', 0.8);
      };
      img.onerror = reject;
    };
    reader.onerror = reject;
  });
};

export default function SettingsPage() {
  const { isAuthenticated, user, organizationName, logout, loading, isDesigner } = useAuth();
  const [dataLoading, setDataLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [notification, setNotification] = useState<{ message: string; type: 'success' | 'error' } | null>(null);
  const [showPassword, setShowPassword] = useState(false);

  const [gmailUser, setGmailUser] = useState('');
  const [gmailAppPassword, setGmailAppPassword] = useState('');
  const [senderName, setSenderName] = useState('');
  const [gmailClientId, setGmailClientId] = useState('');
  const [gmailClientSecret, setGmailClientSecret] = useState('');
  const [organizationTitle, setOrganizationTitle] = useState('');
  const [smtpHost, setSmtpHost] = useState('smtp.gmail.com');
  const [smtpPort, setSmtpPort] = useState('465');
  const [smtpSecure, setSmtpSecure] = useState(true);

  const [paymentMethods, setPaymentMethods] = useState<any[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [showSearchDropdown, setShowSearchDropdown] = useState(false);
  const [countryCode, setCountryCode] = useState('US'); // Default
  const [activeTab, setActiveTab] = useState<'user' | 'email' | 'alerts' | 'payment' | 'wallet'>('user');
  const [designerData, setDesignerData] = useState<any>(null);
  const [designerFullName, setDesignerFullName] = useState('');
  const [designerSpecialty, setDesignerSpecialty] = useState('');
  const [designerCountry, setDesignerCountry] = useState('');
  const [designerSkills, setDesignerSkills] = useState<string[]>([]);
  const [newSkill, setNewSkill] = useState('');
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState('');

  // New Identity State
  const [ownerName, setOwnerName] = useState('');
  const [username, setUsername] = useState('');
  const [whatsapp, setWhatsapp] = useState('');
  const [avatarUrl, setAvatarUrl] = useState('');
  const [uploadingImage, setUploadingImage] = useState(false);
  const [invoiceLogoUrl, setInvoiceLogoUrl] = useState('');
  const [uploadingInvoiceLogo, setUploadingInvoiceLogo] = useState(false);
  const [pointsBalance, setPointsBalance] = useState<number>(0);
  
  // Organization Invoice Details
  const [orgTaxId, setOrgTaxId] = useState('');
  const [orgAddress, setOrgAddress] = useState('');
  const [orgCity, setOrgCity] = useState('');
  const [orgPincode, setOrgPincode] = useState('');
  const [orgState, setOrgState] = useState('');
  const [orgCountry, setOrgCountry] = useState('');

  // External Alerts & Integrations
  const [freelanceEmail, setFreelanceEmail] = useState('');
  const [freelanceAppPassword, setFreelanceAppPassword] = useState('');
  const [binanceApiKey, setBinanceApiKey] = useState('');
  const [binanceApiSecret, setBinanceApiSecret] = useState('');
  const [twilioAccountSid, setTwilioAccountSid] = useState('');
  const [twilioAuthToken, setTwilioAuthToken] = useState('');
  const [twilioPhoneFrom, setTwilioPhoneFrom] = useState('');
  const [twilioPhoneTo, setTwilioPhoneTo] = useState('');

  // Wallet State
  const [transferEmail, setTransferEmail] = useState('');
  const [transferAmount, setTransferAmount] = useState('');
  const [withdrawAmount, setWithdrawAmount] = useState('');
  const [bankDetails, setBankDetails] = useState('');
  const [isProcessingWallet, setIsProcessingWallet] = useState(false);
  const [ledger, setLedger] = useState<any[]>([]);
  const [organizationEscrows, setOrganizationEscrows] = useState<any[]>([]);
  const [designerEscrows, setDesignerEscrows] = useState<any[]>([]);

  // Currency State
  const [currencySearchQuery, setCurrencySearchQuery] = useState('');
  const [showCurrencyDropdown, setShowCurrencyDropdown] = useState(false);
  const [showGatewayDropdown, setShowGatewayDropdown] = useState(false);
  const currentCurrency = typeof window !== 'undefined' ? localStorage.getItem('cadonce_dashboard_currency') || '₹' : '₹';




  const masterGateways = [
    { type: 'Stripe', regions: ['US', 'IN', 'GB', 'EU', 'CA', 'AU'], recommended: ['US', 'CA', 'GB'] },
    { type: 'Razorpay', regions: ['IN'], recommended: ['IN'] },
    { type: 'Wise', regions: ['GB', 'EU', 'AU', 'SG'], recommended: ['GB', 'EU'] },
    { type: 'Payoneer', regions: ['GLOBAL'], recommended: ['GLOBAL'] },
    { type: 'Binance', regions: ['GLOBAL'], recommended: ['GLOBAL'] },
    { type: 'PayPal', regions: ['GLOBAL'], recommended: ['US', 'EU'] },
    { type: 'Airtm', regions: ['LATAM', 'GLOBAL'], recommended: ['LATAM'] },
    { type: 'Bank Account', regions: ['GLOBAL'], recommended: ['GLOBAL'] },
    { type: 'UPI (India)', regions: ['IN'], recommended: ['IN'] }
  ];

  useEffect(() => {
    // Basic Geolocation Detection
    fetch('https://ipapi.co/json/')
      .then(res => res.json())
      .then(data => {
        if (data.country_code) setCountryCode(data.country_code);
      })
      .catch(() => console.log("Geolocation fallback to US"));
  }, []);

  useEffect(() => {
    if (!isAuthenticated || !dataLoading) return;

    const loadAllData = async () => {
      try {
        // Parallelize all data fetching to eliminate sequential bottlenecks
        const [settingsRes, designerRes, ledgerRes, escrowRes] = await Promise.all([
          getMySettings(),
          isDesigner ? getDesignerDb() : Promise.resolve({ designer: null }),
          getPointsLedger(),
          getMyEscrows()
        ]);

        // 1. Process Basic Settings
        const s = (settingsRes.success && settingsRes.settings) ? settingsRes.settings : {} as any;
        const paymentData = s.payment_methods || [];
        const systemConfig = paymentData.find((m: any) => m.id === 'system_config') || {};

        setGmailUser(s.gmailUser || '');
        setGmailAppPassword(s.gmailAppPassword || '');
        setSenderName(s.senderName || organizationName || user?.user_metadata?.organization_name || '');
        setGmailClientId(s.gmailClientId || '');
        setGmailClientSecret(s.gmailClientSecret || '');
        setOrganizationTitle(s.organizationName || organizationName || user?.user_metadata?.organization_name || '');
        setOwnerName(s.ownerName || user?.user_metadata?.full_name || '');
        setUsername(s.username || '');
        setSmtpHost(systemConfig.smtpHost || s.smtpHost || 'smtp.gmail.com');
        setSmtpPort(systemConfig.smtpPort?.toString() || s.smtpPort?.toString() || '465');
        setSmtpSecure(systemConfig.smtpSecure !== undefined ? systemConfig.smtpSecure : (s.smtpSecure !== undefined ? s.smtpSecure : true));
        setOrgTaxId(systemConfig.orgTaxId || s.orgTaxId || '');
        setOrgAddress(systemConfig.orgAddress || s.orgAddress || '');
        setOrgCity(systemConfig.orgCity || s.orgCity || '');
        setOrgPincode(systemConfig.orgPincode || s.orgPincode || '');
        setOrgState(systemConfig.orgState || s.orgState || '');
        setOrgCountry(systemConfig.orgCountry || s.orgCountry || '');
        setInvoiceLogoUrl(systemConfig.invoiceLogoUrl || s.invoiceLogoUrl || '');
        setPaymentMethods(paymentData.filter((m: any) => m.id !== 'system_config'));

        // Alert Integrations
        setFreelanceEmail(systemConfig.freelanceEmail || s.freelanceEmail || '');
        setFreelanceAppPassword(systemConfig.freelanceAppPassword || s.freelanceAppPassword || '');
        setBinanceApiKey(systemConfig.binanceApiKey || s.binanceApiKey || '');
        setBinanceApiSecret(systemConfig.binanceApiSecret || s.binanceApiSecret || '');
        setTwilioAccountSid(systemConfig.twilioAccountSid || s.twilioAccountSid || '');
        setTwilioAuthToken(systemConfig.twilioAuthToken || s.twilioAuthToken || '');
        setTwilioPhoneFrom(systemConfig.twilioPhoneFrom || s.twilioPhoneFrom || '');
        setTwilioPhoneTo(systemConfig.twilioPhoneTo || s.twilioPhoneTo || '');

        // 2. Process Designer Profile if applicable
        if (isDesigner && designerRes.designer) {
          const d = designerRes.designer;
          setDesignerData(d);
          setDesignerFullName(d.fullName || '');
          setDesignerSpecialty(d.specialty || '');
          // Robust Fallback for Country: Check Record -> Metadata -> System Config
          const persistentCountry = d.country || user?.user_metadata?.country || s.country || '';
          setDesignerCountry(persistentCountry);
          setDesignerSkills(d.skills || []);
          setWhatsapp(d.whatsapp || d.mobile || '');
          setAvatarUrl(d.avatarUrl || user?.user_metadata?.avatar_url || '');
          setPointsBalance(d.pointsBalance || 0);
        } else {
          // Client/Organization fallback or data missing
          setWhatsapp(s.whatsapp || user?.user_metadata?.whatsapp || user?.user_metadata?.mobile || '');
          setAvatarUrl(s.avatarUrl || user?.user_metadata?.avatar_url || '');
          setPointsBalance(s.pointsBalance || 0);
        }

        // 3. Process Ledger and Escrows
        if (ledgerRes.success) setLedger(ledgerRes.ledger || []);
        if (escrowRes.success) {
          setOrganizationEscrows(escrowRes.organizationEscrows || []);
          setDesignerEscrows(escrowRes.designerEscrows || []);
        }
      } catch (err) {
        console.error("Critical data load failed", err);
      } finally {
        setDataLoading(false);
      }
    };
    
    loadAllData();
  }, [isAuthenticated, isDesigner, organizationName]);

  const addPaymentMethod = (type: string) => {
    const newMethod = {
      id: Date.now().toString(),
      type,
      label: '',
      value: '',
      note: type === 'PayPal' ? 'Extra 6% fees included' : ''
    };
    setPaymentMethods([...paymentMethods, newMethod]);
    setSearchQuery('');
    setShowGatewayDropdown(false);
    setShowSearchDropdown(false);
  };

  const removePaymentMethod = (id: string) => {
    setPaymentMethods(paymentMethods.filter(m => m.id !== id));
  };

  const updateMethodValue = (id: string, value: string) => {
    setPaymentMethods(paymentMethods.map(m => m.id === id ? { ...m, value } : m));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);

    try {
      if (isDesigner && designerData?.id) {
        // Designer Profile Update
        const { updateDesigner } = await import('@/app/actions');
        const res = await updateDesigner(designerData.id, {
          fullName: designerFullName,
          specialty: designerSpecialty,
          country: designerCountry,
          skills: designerSkills,
          mobile: whatsapp,
          avatarUrl: avatarUrl
        });

        // Add Razorpay Route Sync for Designers
        const bankMethod = paymentMethods.find((m: any) => m.type.toLowerCase().includes('bank account') || m.type.toLowerCase().includes('upi'));
        if (bankMethod && (bankMethod.value || bankMethod.routing)) {
          try {
            const onboardRes = await fetch('/api/onboard-designer', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                name: designerFullName,
                contact: whatsapp,
                bankAccount: {
                  name: bankMethod.holder || designerFullName,
                  ifsc: bankMethod.routing || '',
                  account_number: bankMethod.value || '',
                }
              })
            });
            const data = await onboardRes.json();
            if (data.success) {
               console.log('Successfully linked Razorpay Account ID:', data.razorpay_account_id);
            } else {
               console.error('Razorpay Linking Failed:', data.error);
            }
          } catch (e) {
            console.error('Failed to onboard designer with Razorpay', e);
          }
        }

        // Also save generic settings (like paymentMethods) for Designers
        const { saveAllSettings } = await import('@/app/actions');
        const formData = new FormData();
        formData.append('whatsapp', whatsapp);
        formData.append('username', username);
        formData.append('avatarUrl', avatarUrl);
        formData.append('country', designerCountry);
        formData.append('pointsBalance', pointsBalance.toString());
        await saveAllSettings(formData, paymentMethods);

        if (res.success) {
          setNotification({ message: 'Profile updated successfully!', type: 'success' });
        } else {
          setNotification({ message: res.error || 'Failed to update profile.', type: 'error' });
        }
      } else {
        // Organization Settings Update
        const { saveAllSettings } = await import('@/app/actions');

        const formData = new FormData();
        formData.append('gmailUser', gmailUser);
        formData.append('gmailAppPassword', gmailAppPassword);
        formData.append('senderName', senderName);
        formData.append('gmailClientId', gmailClientId);
        formData.append('gmailClientSecret', gmailClientSecret);
        formData.append('smtpHost', smtpHost);
        formData.append('smtpPort', smtpPort);
        formData.append('smtpSecure', smtpSecure.toString());
        formData.append('orgTaxId', orgTaxId);
        formData.append('orgAddress', orgAddress);
        formData.append('orgCity', orgCity);
        formData.append('orgPincode', orgPincode);
        formData.append('orgState', orgState);
        formData.append('orgCountry', orgCountry);
        formData.append('organizationName', organizationTitle);
        formData.append('ownerName', ownerName);
        formData.append('username', username);
        formData.append('whatsapp', whatsapp);
        formData.append('avatarUrl', avatarUrl);
        formData.append('invoiceLogoUrl', invoiceLogoUrl);
        formData.append('country', designerCountry);
        formData.append('pointsBalance', pointsBalance.toString());
        
        // Alert Integrations
        formData.append('freelanceEmail', freelanceEmail);
        formData.append('freelanceAppPassword', freelanceAppPassword);
        formData.append('binanceApiKey', binanceApiKey);
        formData.append('binanceApiSecret', binanceApiSecret);
        formData.append('twilioAccountSid', twilioAccountSid);
        formData.append('twilioAuthToken', twilioAuthToken);
        formData.append('twilioPhoneFrom', twilioPhoneFrom);
        formData.append('twilioPhoneTo', twilioPhoneTo);

        const res = await saveAllSettings(formData, paymentMethods);

        if (res.success) {
          setNotification({ message: 'Configuration saved successfully!', type: 'success' });
        } else {
          setNotification({ message: res.error || 'Failed to save settings.', type: 'error' });
        }
      }
    } catch (err: any) {
      setNotification({ message: err.message || 'Error saving settings', type: 'error' });
    } finally {
      setIsSaving(false);
      setTimeout(() => setNotification(null), 5000);
    }
  };

  const handleDeleteAccount = async () => {
    if (deleteConfirmText.toLowerCase() !== 'delete my account') {
      setNotification({ message: 'Please type the confirmation text correctly', type: 'error' });
      return;
    }

    setIsDeleting(true);
    try {
      const { deleteMyAccount } = await import('@/app/actions');
      const res = await deleteMyAccount();
      if (res.success) {
        logout();
      } else {
        setNotification({ message: res.error || 'Failed to delete account', type: 'error' });
      }
    } catch (err: any) {
      setNotification({ message: err.message || 'Error deleting account', type: 'error' });
    } finally {
      setIsDeleting(false);
      setShowDeleteModal(false);
    }
  };

  // Smart Filtering Logic
  const filteredGateways = masterGateways
    .filter(g =>
      g.type.toLowerCase().includes(searchQuery.toLowerCase()) &&
      !paymentMethods.some(pm => pm.type === g.type)
    )
    .sort((a, b) => {
      const aRec = a.recommended.includes(countryCode) || a.recommended.includes('GLOBAL');
      const bRec = b.recommended.includes(countryCode) || b.recommended.includes('GLOBAL');
      return aRec === bRec ? 0 : aRec ? -1 : 1;
    });

  if (loading || dataLoading) {
    return (
      <div className="min-h-screen bg-[#0c0a04] flex flex-col items-center justify-center p-6 text-center">
        <div className="relative mb-8">
           <div className="w-16 h-16 border-4 border-yellow-400/20 border-t-yellow-400 rounded-full animate-spin shadow-[0_0_30px_rgba(252,224,3,0.2)]"></div>
           <div className="absolute inset-0 flex items-center justify-center">
             <span className="material-symbols-outlined text-yellow-400 text-xl animate-pulse">settings</span>
           </div>
        </div>
        <h2 className="text-white font-headline font-black text-xl uppercase italic tracking-tighter mb-2 animate-in fade-in slide-in-from-bottom-2 duration-700">Initializing Workstation</h2>
        <p className="text-neutral-500 text-[9px] font-black uppercase tracking-[0.3em]">Synchronizing API Protocols & Encrypted Identity</p>
      </div>
    );
  }

  return (
    <AuthGuard>
      <div className="bg-background text-on-surface font-body min-h-screen pb-24 selection:bg-primary-fixed-dim selection:text-on-primary-fixed">
        {/* Notification Toast */}
        {notification && (
          <div className={`fixed top-20 left-1/2 -translate-x-1/2 z-[250] px-6 py-3 rounded-xl shadow-2xl backdrop-blur-xl border flex items-center gap-3 transition-all duration-300 animate-in fade-in slide-in-from-top-4 ${
            notification.type === 'success' ? 'bg-green-500/20 border-green-500/30 text-green-400' : 'bg-red-500/20 border-red-500/30 text-red-400'
          }`}>
            <span className="material-symbols-outlined text-sm">
              {notification.type === 'success' ? 'check_circle' : 'error'}
            </span>
            <span className="text-xs font-bold uppercase tracking-tight">{notification.message}</span>
          </div>
        )}

        {/* Main Content Container - Executive SaaS Layout */}
        <div className="pt-20 pb-32 px-4 sm:px-8 xl:px-12 w-full space-y-8 animate-in fade-in duration-500">
          
          {/* Top Page Header */}
          <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-6 pb-6 border-b border-zinc-800/80">
            <div className="space-y-1.5">
              <div className="flex items-center gap-3.5">
                <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-yellow-400/20 to-yellow-600/10 border border-yellow-400/30 flex items-center justify-center text-yellow-400 shadow-md shadow-yellow-400/5 shrink-0">
                  <span className="material-symbols-outlined text-xl">tune</span>
                </div>
                <div>
                  <h1 className="font-headline text-2xl sm:text-3xl font-black tracking-tight text-white uppercase leading-none">
                    {loading ? '...' : (
                      isDesigner ? (
                        <>Designer <span className="text-yellow-400">Settings</span></>
                      ) : (
                        <>Organization <span className="text-yellow-400">Settings</span></>
                      )
                    )}
                  </h1>
                  <p className="text-zinc-400 text-xs font-medium tracking-wide mt-1">
                    {isDesigner ? 'Personal credentials, skill portfolio and payout settlement' : 'Manage your organization profile, billing gateways and workspace configuration'}
                  </p>
                </div>
              </div>
            </div>

            {/* Header Right Actions */}
            <div className="flex items-center gap-3 w-full md:w-auto justify-between md:justify-end">
              <div className="hidden sm:flex items-center gap-2 px-3.5 py-2 rounded-xl bg-zinc-900/90 border border-zinc-800 shadow-inner">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse shadow-[0_0_8px_rgba(52,211,153,0.6)]" />
                <span className="text-[11px] font-bold text-zinc-300 uppercase tracking-wider">
                  {isDesigner ? 'Designer Mode' : 'Admin Authority'}
                </span>
              </div>

              <button
                type="button"
                onClick={handleSubmit}
                disabled={isSaving}
                className={`px-6 py-2.5 rounded-xl font-bold uppercase text-xs tracking-wider flex items-center gap-2 transition-all shadow-lg active:scale-95 ${
                  isSaving
                    ? 'bg-yellow-400/20 text-yellow-400/40 cursor-wait'
                    : 'bg-yellow-400 text-black hover:bg-yellow-300 shadow-yellow-400/20 hover:shadow-yellow-400/30 font-black'
                }`}
              >
                <span className="material-symbols-outlined text-base">
                  {isSaving ? 'sync' : 'check_circle'}
                </span>
                <span>{isSaving ? 'Saving...' : 'Save Changes'}</span>
              </button>
            </div>
          </div>

          {/* 12-Column Responsive Settings Architecture */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 w-full items-start">
            
            {/* Left Navigation Column */}
            <div className="lg:col-span-4 xl:col-span-3 space-y-5 lg:sticky lg:top-24 h-fit">
              {/* Tab Navigation Card */}
              <div className="bg-zinc-900/60 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-3 shadow-xl space-y-1.5">
                <div className="px-3 py-2 text-[10px] font-black text-zinc-500 uppercase tracking-[0.2em]">
                  Configuration Modules
                </div>
                {[
                  { id: 'user', label: 'Identity & Profile', icon: 'person', desc: 'Organization Profile & Contact' },
                  { id: 'payment', label: 'Payment Methods', icon: 'payments', desc: 'Bank Accounts & Gateways' },
                  { id: 'email', label: 'Notifications', icon: 'notifications_active', desc: 'Email Protocols & Alerts' },
                  { id: 'alerts', label: 'Platform Alerts', icon: 'webhook', desc: 'Fiverr, Upwork & Phone' },
                  { id: 'wallet', label: 'Wallet & Rewards', icon: 'wallet', desc: 'Points Ledger & Escrows' }
                ].map((tab) => {
                  const isActive = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setActiveTab(tab.id as any)}
                      className={`w-full flex items-center justify-between p-3 rounded-xl transition-all duration-200 group text-left ${
                        isActive
                          ? 'bg-zinc-800/90 text-white border-l-4 border-l-yellow-400 border-y border-r border-zinc-700/60 shadow-lg shadow-black/30'
                          : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/40 border-l-4 border-l-transparent'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 transition-colors ${
                          isActive
                            ? 'bg-yellow-400/10 text-yellow-400'
                            : 'bg-zinc-800/60 text-zinc-400 group-hover:text-yellow-400'
                        }`}>
                          <span className="material-symbols-outlined text-base">{tab.icon}</span>
                        </div>
                        <div className="min-w-0">
                          <p className={`text-xs font-bold tracking-tight truncate leading-tight ${isActive ? 'text-white' : 'text-zinc-300'}`}>
                            {tab.label}
                          </p>
                          <p className="text-[10px] font-medium truncate text-zinc-500 mt-0.5">
                            {tab.desc}
                          </p>
                        </div>
                      </div>
                      <span className={`material-symbols-outlined text-base transition-transform group-hover:translate-x-0.5 ${isActive ? 'text-yellow-400' : 'text-zinc-600'}`}>
                        chevron_right
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Workstation Status & Security Card */}
              <div className="bg-zinc-900/30 border border-zinc-800/60 rounded-2xl p-5 space-y-4 shadow-md">
                <div className="flex items-center justify-between">
                  <span className="text-[9px] font-black text-zinc-500 uppercase tracking-widest">Protocol Ledger</span>
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-green-500/10 text-green-400 border border-green-500/20 text-[8px] font-black uppercase tracking-widest">
                    <span className="w-1.5 h-1.5 rounded-full bg-green-400" />
                    Synchronized
                  </span>
                </div>
                <div className="flex items-baseline justify-between pt-1">
                  <div>
                    <p className="text-[10px] text-zinc-400 uppercase tracking-wider font-bold">Rewards Pool</p>
                    <p className="text-xl font-black text-white tabular-nums tracking-tight">
                      {pointsBalance.toLocaleString()} <span className="text-xs text-yellow-400 font-bold">PTS</span>
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-[10px] text-zinc-400 uppercase tracking-wider font-bold">Security</p>
                    <p className="text-xs font-bold text-zinc-300">TLS 256-bit</p>
                  </div>
                </div>
              </div>

              {/* Danger Zone Quick Trigger */}
              <div className="px-1">
                <button
                  type="button"
                  onClick={() => setShowDeleteModal(true)}
                  className="w-full py-2.5 px-4 rounded-xl border border-red-500/20 bg-red-500/5 hover:bg-red-500/10 text-red-400 hover:text-red-300 text-[10px] font-black uppercase tracking-widest transition-all flex items-center justify-center gap-2"
                >
                  <span className="material-symbols-outlined text-sm">delete_forever</span>
                  Terminate Workstation
                </button>
              </div>
            </div>

            {/* Right Content Column */}
            <div className="lg:col-span-8 xl:col-span-9 space-y-8">
              <form onSubmit={handleSubmit} className="space-y-8 relative">
            {activeTab === 'user' && (
              <div className="space-y-8 animate-in fade-in slide-in-from-bottom-2 duration-300">
                
                {/* Account Profile Card */}
                <div className="bg-zinc-900/60 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 shadow-2xl relative overflow-hidden group">
                  
                  {/* Card Header */}
                  <div className="flex items-center justify-between pb-5 mb-6 border-b border-zinc-800/80 relative z-10">
                    <div className="flex items-center gap-3.5">
                      <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400 shadow-md shadow-yellow-400/5">
                        <span className="material-symbols-outlined text-xl">badge</span>
                      </div>
                      <div>
                        <h3 className="text-base font-bold text-white tracking-tight">Identity & Credentials</h3>
                        <p className="text-xs text-zinc-400 font-normal mt-0.5">
                          {isDesigner ? 'Personal profile and verified contact handles' : 'Organization profile, owner verification and contact details'}
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="relative z-10 flex flex-col md:flex-row gap-8 items-start">
                    {/* Profile Image Uploader */}
                    <div className="w-32 shrink-0 flex flex-col items-center mx-auto md:mx-0 gap-2">
                      <div className="w-28 h-28 rounded-2xl border-2 border-zinc-700/60 p-1 bg-zinc-950/60 relative overflow-hidden group/avatar shadow-xl hover:border-yellow-400/60 transition-all duration-300">
                        <div className="w-full h-full rounded-xl bg-zinc-900 flex items-center justify-center overflow-hidden relative">
                          {avatarUrl ? (
                            <img src={avatarUrl} alt="Profile" className="w-full h-full object-cover transition-all duration-500" />
                          ) : (
                            <span className="material-symbols-outlined text-4xl text-zinc-600">person</span>
                          )}

                          {uploadingImage && (
                            <div className="absolute inset-0 bg-black/70 flex items-center justify-center z-10">
                              <span className="animate-spin material-symbols-outlined text-yellow-400">progress_activity</span>
                            </div>
                          )}
                        </div>

                        <label className="absolute inset-0 cursor-pointer flex flex-col items-center justify-center rounded-xl bg-black/60 opacity-0 hover:opacity-100 group-hover/avatar:opacity-100 transition-all z-20">
                          <input
                            type="file"
                            accept="image/*"
                            className="hidden"
                            onChange={async (e) => {
                              const file = e.target.files?.[0];
                              if (file) {
                                setUploadingImage(true);
                                try {
                                  const resizedBlob = await resizeImage(file, 200, 200);
                                  const resizedFile = new File([resizedBlob], 'profile.jpg', { type: 'image/jpeg' });
                                  const { uploadProfileImage } = await import('@/app/actions');
                                  const formData = new FormData();
                                  formData.append('file', resizedFile);
                                  const res = await uploadProfileImage(formData);
                                  if (res.success && res.url) {
                                    const freshUrl = `${res.url}?t=${Date.now()}`;
                                    setAvatarUrl(freshUrl);
                                    const { supabase } = await import('@/lib/supabase');
                                    await supabase.auth.updateUser({ data: { avatar_url: freshUrl } });
                                    setNotification({ message: 'Profile image optimized and saved!', type: 'success' });
                                  } else {
                                    throw new Error(res.error || 'Upload rejected by server');
                                  }
                                } catch (err: any) {
                                  console.error('Resize/Upload failed:', err);
                                  setNotification({ message: `Optimization failed: ${err.message}`, type: 'error' });
                                } finally {
                                  setUploadingImage(false);
                                }
                              }
                            }}
                          />
                          <span className="material-symbols-outlined text-white text-xl">photo_camera</span>
                          <span className="text-[9px] font-bold text-white uppercase tracking-wider mt-0.5">Upload</span>
                        </label>
                      </div>
                      <span className="text-[10px] text-zinc-500 font-medium text-center">Square image / logo</span>
                    </div>

                    <div className="flex-1 w-full grid grid-cols-1 sm:grid-cols-2 gap-5">
                      {isDesigner ? (
                        <div className="col-span-1 sm:col-span-2 space-y-1.5">
                          <label className="text-xs font-semibold text-zinc-300 ml-0.5">Professional Identity</label>
                          <input
                            value={designerFullName}
                            onChange={(e) => setDesignerFullName(e.target.value)}
                            className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                            placeholder="Your Full Name"
                          />
                        </div>
                      ) : (
                        <>
                          <div className="space-y-1.5">
                            <label className="text-xs font-semibold text-zinc-300 ml-0.5">Organization Name</label>
                            <input
                              value={organizationTitle}
                              onChange={(e) => setOrganizationTitle(e.target.value)}
                              className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                              placeholder="e.g. Minecom Studios"
                            />
                          </div>
                          <div className="space-y-1.5">
                            <label className="text-xs font-semibold text-zinc-300 ml-0.5">Owner / Director Name</label>
                            <input
                              value={ownerName}
                              onChange={(e) => setOwnerName(e.target.value)}
                              className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                              placeholder="Legal Full Name"
                            />
                          </div>
                        </>
                      )}
                      
                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">Username (Portfolio URL)</label>
                        <input
                          value={username}
                          onChange={(e) => setUsername(e.target.value.replace(/[^a-zA-Z0-9_-]/g, ''))}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="e.g. minecom"
                        />
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">Official WhatsApp</label>
                        <input
                          value={whatsapp}
                          onChange={(e) => setWhatsapp(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="+91 00000 00000"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-400 ml-0.5">Registered Email (Read Only)</label>
                        <div className="relative">
                          <div className="absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-500">
                            <span className="material-symbols-outlined text-base">lock</span>
                          </div>
                          <input
                            className="w-full bg-zinc-900/40 border border-zinc-800/60 rounded-xl py-2.5 pl-10 pr-4 text-sm font-medium text-zinc-400 cursor-not-allowed"
                            readOnly
                            value={user?.email || ''}
                          />
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Designer Skills */}
                  {isDesigner && (
                    <div className="mt-8 pt-6 border-t border-zinc-800/60 relative z-10">
                      <p className="text-[10px] font-black text-zinc-400 uppercase tracking-widest mb-3">Skills & Expertise</p>
                      <div className="flex flex-wrap gap-2 mb-4">
                        {designerSkills.map((skill: string) => (
                          <div key={skill} className="group/skill relative">
                            <span className="px-3 py-1.5 bg-white/5 border border-white/10 rounded-xl text-[10px] font-bold text-white uppercase tracking-tighter flex items-center gap-2">
                              {skill}
                              <button
                                type="button"
                                onClick={() => setDesignerSkills(designerSkills.filter(s => s !== skill))}
                                className="opacity-40 hover:opacity-100 hover:text-red-400 transition-all"
                              >
                                <span className="material-symbols-outlined text-[14px]">close</span>
                              </button>
                            </span>
                          </div>
                        ))}
                      </div>
                      <div className="flex gap-2">
                        <input
                          value={newSkill}
                          onChange={(e) => setNewSkill(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              if (newSkill.trim() && !designerSkills.includes(newSkill.trim())) {
                                setDesignerSkills([...designerSkills, newSkill.trim()]);
                                setNewSkill('');
                              }
                            }
                          }}
                          placeholder="Add Skill (Press Enter)"
                          className="flex-1 bg-black/40 border border-zinc-800 rounded-xl px-4 py-2.5 text-xs text-white focus:ring-1 focus:ring-yellow-400 outline-none transition-all uppercase tracking-widest"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            if (newSkill.trim() && !designerSkills.includes(newSkill.trim())) {
                              setDesignerSkills([...designerSkills, newSkill.trim()]);
                              setNewSkill('');
                            }
                          }}
                          className="px-4 py-2.5 bg-yellow-400 text-black rounded-xl hover:scale-105 active:scale-95 transition-all font-black text-xs"
                        >
                          <span className="material-symbols-outlined text-sm">add</span>
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {/* Organization Invoice Details Card */}
                {!isDesigner && (
                  <div className="bg-zinc-900/60 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 shadow-2xl relative overflow-hidden">
                    <div className="flex items-center justify-between pb-5 mb-6 border-b border-zinc-800/80">
                      <div className="flex items-center gap-3.5">
                        <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400 shadow-md shadow-yellow-400/5">
                          <span className="material-symbols-outlined text-xl">receipt_long</span>
                        </div>
                        <div>
                          <h3 className="text-base font-bold text-white tracking-tight">Invoice Details & Legal Registration</h3>
                          <p className="text-xs text-zinc-400 font-normal mt-0.5">
                            Official billing details used on client project invoices & GST compliance
                          </p>
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                      {/* Invoice Brand Logo Uploader */}
                      <div className="md:col-span-2 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-xl bg-zinc-950/60 border border-zinc-800/80">
                        <div className="flex items-center gap-4">
                          <div className="w-28 h-16 rounded-xl bg-white border border-zinc-700 flex items-center justify-center p-2 overflow-hidden shrink-0">
                            {invoiceLogoUrl ? (
                              <img
                                src={invoiceLogoUrl}
                                alt="Invoice Logo"
                                className="max-w-full max-h-full object-contain"
                              />
                            ) : (
                              <span className="text-[10px] font-bold text-zinc-400 uppercase tracking-wider text-center">
                                Default Badge
                              </span>
                            )}
                          </div>
                          <div>
                            <p className="text-xs font-semibold text-white">Invoice Brand Logo</p>
                            <p className="text-[11px] text-zinc-400 mt-0.5">
                              Displayed in the top-right header of client invoices (PNG, SVG, JPG, or WebP).
                            </p>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0 w-full sm:w-auto">
                          <label className="flex-1 sm:flex-initial cursor-pointer px-3.5 py-2 rounded-xl bg-yellow-400 hover:bg-yellow-300 text-black font-bold text-xs flex items-center justify-center gap-1.5 transition">
                            <input
                              type="file"
                              accept="image/png,image/jpeg,image/webp,image/svg+xml"
                              className="hidden"
                              disabled={uploadingInvoiceLogo}
                              onChange={async (e) => {
                                const file = e.target.files?.[0];
                                if (!file) return;
                                setUploadingInvoiceLogo(true);
                                try {
                                  const { uploadInvoiceLogo } = await import('@/app/actions');
                                  const fd = new FormData();
                                  fd.append('file', file);
                                  const res = await uploadInvoiceLogo(fd);
                                  if (res.success && res.url) {
                                    setInvoiceLogoUrl(res.url);
                                    setNotification({
                                      message: 'Invoice logo uploaded and saved!',
                                      type: 'success',
                                    });
                                  } else {
                                    throw new Error(res.error || 'Logo upload failed');
                                  }
                                } catch (err: any) {
                                  setNotification({
                                    message: `Logo upload failed: ${err.message}`,
                                    type: 'error',
                                  });
                                } finally {
                                  setUploadingInvoiceLogo(false);
                                  e.target.value = '';
                                }
                              }}
                            />
                            <span className="material-symbols-outlined text-sm">
                              {uploadingInvoiceLogo ? 'progress_activity' : 'upload'}
                            </span>
                            <span>{uploadingInvoiceLogo ? 'Uploading...' : 'Upload Logo'}</span>
                          </label>
                          {invoiceLogoUrl && (
                            <button
                              type="button"
                              onClick={() => setInvoiceLogoUrl('')}
                              className="px-3 py-2 rounded-xl bg-zinc-900 hover:bg-red-500/10 border border-zinc-800 hover:border-red-500/30 text-xs font-medium text-zinc-300 hover:text-red-400 transition"
                            >
                              Remove
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">Country</label>
                        <CountrySearch 
                          name="orgCountry"
                          defaultValue={orgCountry} 
                          onChange={(val) => setOrgCountry(val)} 
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">{getTaxIdLabel(orgCountry).toUpperCase()}</label>
                        <input
                          value={orgTaxId}
                          onChange={(e) => setOrgTaxId(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder={`Enter ${getTaxIdLabel(orgCountry)}`}
                        />
                      </div>
                      <div className="space-y-1.5 md:col-span-2">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">Registered Address</label>
                        <input
                          value={orgAddress}
                          onChange={(e) => setOrgAddress(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="123 Business Boulevard, Suite 100"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">City</label>
                        <input
                          value={orgCity}
                          onChange={(e) => setOrgCity(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="City"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">State / Province</label>
                        <input
                          value={orgState}
                          onChange={(e) => setOrgState(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="State / Province"
                        />
                      </div>
                      <div className="space-y-1.5 md:col-span-2">
                        <label className="text-xs font-semibold text-zinc-300 ml-0.5">Pincode / Postal Code</label>
                        <input
                          value={orgPincode}
                          onChange={(e) => setOrgPincode(e.target.value)}
                          className="w-full bg-zinc-950/60 border border-zinc-800 hover:border-zinc-700 rounded-xl px-4 py-2.5 text-white font-medium text-sm focus:border-yellow-400/80 focus:ring-2 focus:ring-yellow-400/10 outline-none transition-all shadow-inner"
                          placeholder="Pincode / Postal Code"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {/* DASHBOARD DISPLAY CARD */}
                <div className="bg-zinc-900/60 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 shadow-2xl relative">
                  <div className="flex items-center justify-between pb-5 mb-6 border-b border-zinc-800/80">
                    <div className="flex items-center gap-3.5">
                      <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400 shadow-md shadow-yellow-400/5">
                        <span className="material-symbols-outlined text-xl">currency_exchange</span>
                      </div>
                      <div>
                        <h3 className="text-base font-bold text-white tracking-tight">Dashboard Display & Currency</h3>
                        <p className="text-xs text-zinc-400 font-normal mt-0.5">Configure global financial metric conversion and display currency</p>
                      </div>
                    </div>
                    <div className="p-2 bg-zinc-800/60 rounded-xl border border-zinc-700/60 text-yellow-400">
                      <span className="material-symbols-outlined text-base">trending_up</span>
                    </div>
                  </div>

                  <div className="bg-zinc-950/50 border border-zinc-800/80 rounded-xl p-5">
                    <div className="mb-3">
                      <p className="text-xs font-bold text-zinc-200">Primary Currency</p>
                      <p className="text-[11px] text-zinc-500 font-normal mt-0.5">Applied to all project estimations, client invoices, and metrics</p>
                    </div>

                    <div className="relative">
                      <button
                        type="button"
                        onClick={() => setShowCurrencyDropdown(!showCurrencyDropdown)}
                        className="w-full flex items-center justify-between px-4 py-3 bg-zinc-900/80 border border-zinc-800 hover:border-zinc-700 rounded-xl transition-all shadow-inner"
                      >
                        <span className="text-sm font-bold text-white">
                          {GLOBAL_CURRENCIES.find(c => c.symbol === currentCurrency)?.code || 'CURRENCY'} ({currentCurrency}) - {GLOBAL_CURRENCIES.find(c => c.symbol === currentCurrency)?.label}
                        </span>
                        <span className="material-symbols-outlined text-yellow-400">expand_more</span>
                      </button>

                      {showCurrencyDropdown && (
                        <div className="absolute top-full left-0 mt-2 w-full bg-zinc-900 border border-zinc-800 rounded-xl shadow-[0_25px_60px_rgba(0,0,0,0.8)] z-[100] overflow-hidden p-3 backdrop-blur-3xl animate-in zoom-in-95 duration-200">
                          <div className="relative mb-3">
                            <span className="absolute left-3 top-1/2 -translate-y-1/2 material-symbols-outlined text-zinc-500 text-sm">search</span>
                            <input
                              type="text"
                              placeholder="Search global currencies..."
                              value={currencySearchQuery}
                              onChange={(e) => setCurrencySearchQuery(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-lg pl-10 pr-4 py-2.5 text-xs text-white focus:outline-none focus:border-yellow-400/50 transition-all font-mono"
                              autoFocus
                            />
                          </div>
                          <div className="max-h-60 overflow-y-auto space-y-1 custom-scrollbar">
                            {GLOBAL_CURRENCIES.filter(c => 
                              c.label.toLowerCase().includes(currencySearchQuery.toLowerCase()) || 
                              c.code.toLowerCase().includes(currencySearchQuery.toLowerCase()) ||
                              c.symbol.includes(currencySearchQuery)
                            ).map((curr) => (
                              <button
                                key={curr.code}
                                type="button"
                                onClick={() => {
                                  localStorage.setItem('cadonce_dashboard_currency', curr.symbol);
                                  setNotification({ message: `Protocol Updated: Dashboard synchronized to ${curr.code}`, type: 'success' });
                                  setTimeout(() => window.location.reload(), 1000);
                                }}
                                className={`w-full text-left px-4 py-3 rounded-lg transition-all flex items-center justify-between group ${currentCurrency === curr.symbol ? 'bg-yellow-400 text-black' : 'hover:bg-white/5 text-zinc-400 hover:text-white'}`}
                              >
                                <div className="flex items-center gap-3">
                                  <span className={`text-xs font-black ${currentCurrency === curr.symbol ? 'text-black' : 'text-yellow-400'}`}>{curr.symbol}</span>
                                  <div>
                                    <p className="text-[10px] font-black uppercase tracking-tight">{curr.code}</p>
                                    <p className={`text-[8px] font-bold ${currentCurrency === curr.symbol ? 'text-black/60' : 'text-zinc-600'}`}>{curr.label}</p>
                                  </div>
                                </div>
                                {currentCurrency === curr.symbol && <span className="material-symbols-outlined text-sm">check_circle</span>}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Designer Payout Information Section - Only for Designers */}
                {isDesigner && (
                  <div className="group relative bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 hover:border-yellow-400/30 transition-all duration-300 overflow-hidden shadow-xl">
                    <div className="absolute top-0 right-0 p-8 opacity-5 group-hover:opacity-10 transition-opacity z-10 text-yellow-400 pointer-events-none">
                      <span className="material-symbols-outlined text-7xl">payments</span>
                    </div>

                    <div className="relative z-20">
                      <h3 className="text-lg font-black text-white uppercase tracking-tight mb-1">Payout Settlement</h3>
                      <p className="text-[10px] text-zinc-400 font-bold uppercase tracking-widest">Where you receive your project earnings and payouts</p>
                      
                      <div className="mt-6 p-5 bg-yellow-400/5 rounded-xl border border-yellow-400/10 mb-6">
                        <p className="text-[10px] text-yellow-400/90 font-black leading-relaxed uppercase tracking-widest flex items-center gap-3">
                          <span className="material-symbols-outlined text-base">info</span>
                          Manage your settlement protocols in the "Payment Method" tab to ensure synchronized global payouts.
                        </p>
                      </div>

                      <button
                        type="button"
                        onClick={() => setActiveTab('payment')}
                        className="w-full py-3.5 rounded-xl bg-zinc-900 border border-zinc-800 text-[10px] font-black text-white uppercase tracking-widest hover:border-yellow-400/50 transition-all flex items-center justify-center gap-2.5"
                      >
                        <span className="material-symbols-outlined text-base text-yellow-400">settings_suggest</span>
                        Configure Receiving Protocols
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeTab === 'email' && (
              <div className="space-y-6 animate-in fade-in slide-in-from-bottom-2 duration-300">
                {/* SMTP / Notification Protocol Card */}
                <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 shadow-xl relative overflow-hidden group">
                  <div className="absolute top-0 right-0 p-8 opacity-5 group-hover:opacity-10 transition-opacity text-yellow-400 pointer-events-none">
                    <span className="material-symbols-outlined text-7xl">notifications_active</span>
                  </div>

                  <div className="relative z-20">
                    <div className="flex items-center justify-between pb-6 mb-6 border-b border-zinc-800/60">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400">
                          <span className="material-symbols-outlined text-xl">notifications_active</span>
                        </div>
                        <div>
                          <h3 className="text-lg font-black uppercase tracking-tight text-white">Notification Protocol</h3>
                          <p className="text-[10px] text-zinc-400 font-bold uppercase tracking-widest mt-0.5">Configure your email gateway for client and designer alerts</p>
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                      <div className="col-span-2 md:col-span-1 space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">SMTP Host</label>
                        <input
                          value={smtpHost}
                          onChange={(e) => setSmtpHost(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                          placeholder="smtp.gmail.com"
                        />
                      </div>
                      <div className="col-span-2 md:col-span-1 grid grid-cols-2 gap-5">
                        <div className="space-y-1.5">
                          <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">SMTP Port</label>
                          <input
                            value={smtpPort}
                            onChange={(e) => setSmtpPort(e.target.value)}
                            className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                            placeholder="465"
                          />
                        </div>
                        <div className="space-y-1.5 flex flex-col justify-end">
                          <label className="flex items-center gap-2.5 cursor-pointer h-[46px] bg-black/40 border border-zinc-800 rounded-xl px-4 text-sm text-white font-semibold hover:border-yellow-400/50 transition-all">
                            <input 
                              type="checkbox" 
                              checked={smtpSecure}
                              onChange={(e) => setSmtpSecure(e.target.checked)}
                              className="accent-yellow-400 w-4 h-4 rounded"
                            />
                            <span className="text-[10px] uppercase tracking-widest mt-0.5">Secure SSL</span>
                          </label>
                        </div>
                      </div>

                      <div className="col-span-2 space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Sender Name (Alias)</label>
                        <input
                          value={senderName}
                          onChange={(e) => setSenderName(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                          placeholder="My CAD Organization"
                        />
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Email Address</label>
                        <input
                          type="email"
                          value={gmailUser}
                          onChange={(e) => setGmailUser(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                          placeholder="alerts@domain.com"
                        />
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">App Password / Secret</label>
                        <input
                          type="password"
                          value={gmailAppPassword}
                          onChange={(e) => setGmailAppPassword(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                          placeholder="••••••••••••••••"
                        />
                      </div>
                      <div className="col-span-2 mt-4 pt-4 border-t border-zinc-800/60 flex flex-col sm:flex-row items-center justify-between gap-4">
                        <div>
                          <p className="text-[10px] text-zinc-300 uppercase tracking-widest font-bold">Google API Integration</p>
                          <p className="text-[9px] text-zinc-500 font-medium">Connect via OAuth to read inbox and auto-send transfer links</p>
                        </div>
                        <a
                          href="/api/gmail/auth"
                          className="px-6 py-2.5 bg-white text-black font-black text-[10px] uppercase tracking-widest rounded-xl hover:brightness-90 transition-all flex items-center gap-2"
                        >
                          <span className="material-symbols-outlined text-sm">link</span>
                          Connect Google Account
                        </a>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'alerts' && (
              <div className="space-y-6 animate-in fade-in slide-in-from-bottom-2 duration-300">
                <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 shadow-xl relative overflow-hidden group">
                  <div className="absolute top-0 right-0 p-8 opacity-5 group-hover:opacity-10 transition-opacity text-yellow-400 pointer-events-none">
                    <span className="material-symbols-outlined text-7xl">webhook</span>
                  </div>

                  <div className="relative z-20">
                    <div className="flex items-center justify-between pb-6 mb-6 border-b border-zinc-800/60">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400">
                          <span className="material-symbols-outlined text-xl">webhook</span>
                        </div>
                        <div>
                          <h3 className="text-lg font-black uppercase tracking-tight text-white">External Alert Integrations</h3>
                          <p className="text-[10px] text-zinc-400 font-bold uppercase tracking-widest mt-0.5">Connect Fiverr, Upwork, Binance P2P and Automated Phone Calls</p>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-8">
                      
                      {/* Fiverr & Upwork */}
                      <div className="space-y-5 border-b border-zinc-800/60 pb-8">
                        <div className="flex items-center gap-3">
                          <div className="w-9 h-9 rounded-xl bg-green-500/10 border border-green-500/20 flex items-center justify-center text-green-400">
                            <span className="material-symbols-outlined text-base">mail</span>
                          </div>
                          <div>
                            <h4 className="text-sm font-black text-white uppercase tracking-widest">Freelance Platforms (Fiverr/Upwork)</h4>
                            <p className="text-[10px] text-zinc-500 font-medium">Connect your email to parse incoming order notifications automatically</p>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                          <div className="space-y-1.5">
                            <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Registered Email ID</label>
                            <input
                              type="email"
                              value={freelanceEmail}
                              onChange={(e) => setFreelanceEmail(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                              placeholder="freelance@domain.com"
                            />
                          </div>
                          <div className="space-y-1.5">
                            <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Email App Password</label>
                            <input
                              type="password"
                              value={freelanceAppPassword}
                              onChange={(e) => setFreelanceAppPassword(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                              placeholder="••••••••••••••••"
                            />
                          </div>
                        </div>
                      </div>

                      {/* Binance P2P */}
                      <div className="space-y-5 border-b border-zinc-800/60 pb-8">
                        <div className="flex items-center gap-3">
                          <div className="w-9 h-9 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400">
                            <span className="material-symbols-outlined text-base">currency_bitcoin</span>
                          </div>
                          <div>
                            <h4 className="text-sm font-black text-white uppercase tracking-widest">Binance P2P Notifications</h4>
                            <p className="text-[10px] text-zinc-500 font-medium">Synchronize wallet and crypto payment alerts</p>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                          <div className="space-y-1.5">
                            <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Binance API Key</label>
                            <input
                              value={binanceApiKey}
                              onChange={(e) => setBinanceApiKey(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                              placeholder="Key..."
                            />
                          </div>
                          <div className="space-y-1.5">
                            <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Binance API Secret</label>
                            <input
                              type="password"
                              value={binanceApiSecret}
                              onChange={(e) => setBinanceApiSecret(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                              placeholder="Secret..."
                            />
                          </div>
                        </div>
                      </div>

                      {/* Phone Call Alerts (Twilio) */}
                      <div className="space-y-5">
                        <div className="flex items-center gap-3">
                          <div className="w-9 h-9 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-blue-400">
                            <span className="material-symbols-outlined text-base">call</span>
                          </div>
                          <div>
                            <h4 className="text-sm font-black text-white uppercase tracking-widest">Phone Call Alerts</h4>
                            <p className="text-[10px] text-zinc-500 font-medium">Receive automated voice calls from CADONCE when critical alerts trigger</p>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                          <div className="space-y-1.5 md:col-span-2 max-w-xl">
                            <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Your Phone Number (To Receive Calls)</label>
                            <input
                              value={twilioPhoneTo}
                              onChange={(e) => setTwilioPhoneTo(e.target.value)}
                              className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                              placeholder="+1987654321"
                            />
                          </div>
                        </div>
                      </div>

                    </div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'payment' && (
              <div className="space-y-6 animate-in fade-in slide-in-from-bottom-2 duration-300">
                {/* Unified Payment Protocols Header */}
                <section className="space-y-6">
                  <div className="bg-zinc-900/90 border border-zinc-800/80 rounded-2xl p-6 sm:p-8 relative z-30 group shadow-xl">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 relative z-10">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-yellow-400/10 border border-yellow-400/20 flex items-center justify-center text-yellow-400 shadow-lg shrink-0">
                          <span className="material-symbols-outlined text-xl">payments</span>
                        </div>
                        <div>
                          <h2 className="text-lg font-black tracking-tight text-white uppercase">Payment Protocols</h2>
                          <p className="text-[10px] font-bold text-zinc-400 uppercase tracking-widest mt-0.5">Select & Configure Billing Gateways &amp; Bank Accounts</p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2.5 relative">
                        <button
                          type="button"
                          onClick={() => addPaymentMethod('Bank Account')}
                          className="flex items-center gap-2 px-4 py-2.5 bg-zinc-800 hover:bg-zinc-700 border border-zinc-700 text-white rounded-xl font-bold text-xs uppercase tracking-wider transition-all active:scale-95"
                        >
                          <span className="material-symbols-outlined text-sm text-yellow-400">account_balance</span>
                          Add Bank
                        </button>
                        <div className="relative">
                          <button
                            type="button"
                            onClick={() => setShowGatewayDropdown(!showGatewayDropdown)}
                            className="flex items-center gap-2 px-5 py-2.5 bg-yellow-400 text-black rounded-xl font-black text-xs uppercase tracking-wider hover:brightness-110 transition-all shadow-md active:scale-95"
                          >
                            <span className="material-symbols-outlined text-sm">add_circle</span>
                            Add Protocol
                          </button>

                          {showGatewayDropdown && (
                            <>
                              <div
                                className="fixed inset-0 z-40"
                                onClick={() => setShowGatewayDropdown(false)}
                              />
                              <div className="absolute right-0 mt-2 w-72 bg-[#14161b] border border-zinc-700 rounded-xl shadow-[0_25px_60px_rgba(0,0,0,0.95)] z-50 overflow-hidden p-3 animate-in zoom-in-95 duration-200">
                                <div className="relative mb-3">
                                  <span className="absolute left-3 top-1/2 -translate-y-1/2 material-symbols-outlined text-zinc-500 text-sm">search</span>
                                  <input
                                    type="text"
                                    placeholder="Search Protocols..."
                                    value={searchQuery}
                                    onChange={(e) => setSearchQuery(e.target.value)}
                                    className="w-full bg-[#0b0c0e] border border-zinc-800 rounded-lg pl-10 pr-4 py-2.5 text-xs text-white focus:outline-none focus:border-yellow-400/50 transition-all font-mono"
                                    autoFocus
                                  />
                                </div>
                                <div className="max-h-60 overflow-y-auto space-y-1 custom-scrollbar">
                                  {/* Unified Search Results */}
                                  {isDesigner ? (
                                    // Designer Specific Methods
                                    [
                                      { type: 'UPI (India)', icon: 'bolt', recommended: true },
                                      { type: 'Bank Account', icon: 'account_balance', recommended: true }
                                    ]
                                      .filter(g =>
                                        g.type.toLowerCase().includes(searchQuery.toLowerCase())
                                      )
                                      .map((g: any) => (
                                        <button
                                          key={g.type}
                                          type="button"
                                          onClick={() => addPaymentMethod(g.type)}
                                          className="w-full text-left px-4 py-3 hover:bg-yellow-400 hover:text-black rounded-lg transition-all flex items-center justify-between group"
                                        >
                                          <div className="flex items-center gap-3">
                                            <span className="material-symbols-outlined text-lg">{g.icon}</span>
                                            <p className="text-[10px] font-black uppercase tracking-tight">{g.type}</p>
                                          </div>
                                          <span className="text-[6px] font-black opacity-60 uppercase tracking-widest group-hover:text-black/60">Recommended</span>
                                        </button>
                                      ))
                                  ) : (
                                    // Organization Standard Methods (Multiple accounts allowed)
                                    [
                                      { type: 'Bank Account', icon: 'account_balance', recommended: true },
                                      { type: 'Binance', icon: 'currency_bitcoin', recommended: true },
                                      { type: 'Payoneer', icon: 'language', recommended: true },
                                      { type: 'PayPal', icon: 'payments', recommended: true },
                                      { type: 'Airtm', icon: 'cloud', recommended: true },
                                      ...masterGateways.filter(g => !['Binance', 'Payoneer', 'PayPal', 'Airtm', 'Bank Account'].includes(g.type))
                                    ]
                                      .filter(g =>
                                        g.type.toLowerCase().includes(searchQuery.toLowerCase())
                                      )
                                      .map((g: any) => {
                                        const isRec = g.recommended === true || (g.recommended && (g.recommended.includes(countryCode) || g.recommended.includes('GLOBAL')));
                                        return (
                                          <button
                                            key={g.type}
                                            type="button"
                                            onClick={() => addPaymentMethod(g.type)}
                                            className="w-full text-left px-4 py-3 hover:bg-yellow-400 hover:text-black rounded-lg transition-all flex items-center justify-between group"
                                          >
                                            <div className="flex items-center gap-3">
                                              <span className="material-symbols-outlined text-lg">
                                                {g.icon || (g.type === 'Stripe' ? 'credit_card' : 'account_balance_wallet')}
                                              </span>
                                              <p className="text-[10px] font-black uppercase tracking-tight">{g.type}</p>
                                            </div>
                                            {isRec && <span className="text-[6px] font-black opacity-60 uppercase tracking-widest group-hover:text-black/60">Recommended</span>}
                                          </button>
                                        );
                                      })
                                  )}
                                </div>
                              </div>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Active Methods List */}
                  <div className="grid grid-cols-1 gap-6">
                    {paymentMethods.length === 0 && (
                      <div className="bg-zinc-900/30 border border-dashed border-zinc-800 rounded-2xl p-12 text-center">
                        <span className="material-symbols-outlined text-zinc-700 text-5xl mb-4">account_balance_wallet</span>
                        <p className="text-[12px] font-bold text-zinc-400 uppercase tracking-[0.2em]">No Active Gateways</p>
                        <p className="text-[9px] text-zinc-600 uppercase tracking-widest mt-2">Add a gateway above to begin configuration</p>
                      </div>
                    )}
                    {paymentMethods.map((method) => {
                      const isBank = method.type.toLowerCase().includes('bank account');

                      return (
                        <div key={method.id} className="bg-zinc-900/70 border border-zinc-800/80 rounded-2xl p-6 sm:p-8 relative z-10 group hover:border-yellow-400/30 transition-all shadow-xl">
                          <div className="flex flex-col md:flex-row gap-6">
                            <div className="w-14 h-14 bg-black border border-zinc-800 rounded-xl flex items-center justify-center text-zinc-400 group-hover:text-yellow-400 transition-colors shrink-0 shadow-inner">
                              <span className="material-symbols-outlined text-2xl">
                                {method.type === 'Binance' ? 'currency_bitcoin' :
                                  method.type === 'PayPal' ? 'payments' :
                                    method.type === 'Payoneer' ? 'language' :
                                      method.type.includes('UPI') ? 'bolt' :
                                        isBank ? 'account_balance' : 'account_balance_wallet'}
                              </span>
                            </div>
                            <div className="flex-1 space-y-6">
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                                <div>
                                  <label className="text-xs font-black text-white tracking-wider uppercase block mb-1">
                                    {method.type}{method.label ? ` — ${method.label}` : ''}
                                  </label>
                                  <div className="flex gap-2">
                                    {method.type === 'PayPal' && <span className="text-[8px] font-black bg-red-500/10 text-red-400 px-2 py-0.5 rounded-md uppercase">Protocol Fee: +6%</span>}
                                    {method.type === 'Binance' && <span className="text-[8px] font-black bg-green-500/10 text-green-400 px-2 py-0.5 rounded-md uppercase">Protocol Fee: 0%</span>}
                                  </div>
                                </div>
                                <div className="flex items-center gap-2.5 w-full sm:w-auto">
                                  <input
                                    value={method.label || ''}
                                    onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, label: e.target.value } : m))}
                                    className="sm:w-64 flex-1 bg-black/40 border border-zinc-800 rounded-xl px-3 py-2 text-xs text-white placeholder:text-zinc-500 focus:border-yellow-400 outline-none transition-all"
                                    placeholder="Account Nickname (e.g. HDFC Business)"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => removePaymentMethod(method.id)}
                                    title="Remove payment method"
                                    className="w-8 h-8 rounded-xl bg-red-500/10 text-red-500 flex items-center justify-center hover:bg-red-500 hover:text-white transition-all shrink-0"
                                  >
                                    <span className="material-symbols-outlined text-sm">close</span>
                                  </button>
                                </div>
                              </div>

                              {isBank ? (
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Account Holder</p>
                                    <input
                                      value={method.holder || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, holder: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="Full Name"
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Account Number</p>
                                    <input
                                      value={method.value || ''}
                                      onChange={(e) => updateMethodValue(method.id, e.target.value)}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="Account #"
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">
                                      {method.type.includes('USA') ? 'Routing Number' :
                                        method.type.includes('UK') ? 'Sort Code / IBAN' :
                                          method.type.includes('Australia') ? 'BSB Code' :
                                            (method.type.includes('India') || isDesigner) ? 'IFSC Code' : 'Transit / Swift'}
                                    </p>
                                    <input
                                      value={method.routing || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, routing: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder={(method.type.includes('India') || isDesigner) ? 'IFSC Code (e.g. SBIN0...)' : 'Code'}
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Bank Name</p>
                                    <input
                                      value={method.bankName || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, bankName: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="Bank Name"
                                    />
                                  </div>
                                </div>
                               ) : method.type === 'Razorpay' ? (
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Razorpay Key ID</p>
                                    <input
                                      value={method.key_id || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, key_id: e.target.value, value: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="rzp_live_..."
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Razorpay Key Secret</p>
                                    <input
                                      type="password"
                                      value={method.key_secret || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, key_secret: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="••••••••••••••••"
                                    />
                                  </div>
                                </div>
                              ) : method.type === 'Stripe' ? (
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Stripe Publishable Key</p>
                                    <input
                                      value={method.publishable_key || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, publishable_key: e.target.value, value: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="pk_live_..."
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Stripe Secret Key</p>
                                    <input
                                      type="password"
                                      value={method.secret_key || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, secret_key: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="sk_live_..."
                                    />
                                  </div>
                                </div>
                              ) : method.type === 'PayPal' ? (
                                <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">PayPal Email</p>
                                    <input
                                      value={method.email || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, email: e.target.value, value: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="paypal@example.com"
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">PayPal Client ID</p>
                                    <input
                                      value={method.client_id || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, client_id: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="Client ID (Optional)"
                                    />
                                  </div>
                                  <div className="space-y-1.5">
                                    <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">PayPal Client Secret</p>
                                    <input
                                      type="password"
                                      value={method.client_secret || ''}
                                      onChange={(e) => setPaymentMethods(paymentMethods.map(m => m.id === method.id ? { ...m, client_secret: e.target.value } : m))}
                                      className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                      placeholder="Client Secret (Optional)"
                                    />
                                  </div>
                                </div>
                              ) : (
                                <div className="space-y-1.5">
                                  <p className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Settlement Address</p>
                                  <input
                                    value={method.value}
                                    onChange={(e) => updateMethodValue(method.id, e.target.value)}
                                    className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-mono text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 outline-none transition-all"
                                    placeholder={method.type.includes('UPI') ? 'Enter UPI ID (e.g. name@bank)' : `Enter ${method.type} address...`}
                                  />
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              </div>
            )}

            {/* Wallet & Rewards Tab */}
            {activeTab === 'wallet' && (
              <div className="space-y-6 animate-in fade-in slide-in-from-bottom-4 duration-500">
                {/* Points Mastercard */}
                <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 relative overflow-hidden group shadow-xl">
                  <div className="absolute top-0 right-0 p-8 opacity-5 group-hover:opacity-10 transition-opacity text-yellow-400 pointer-events-none">
                    <span className="material-symbols-outlined text-8xl">toll</span>
                  </div>

                  <div className="relative z-10">
                    <p className="text-[10px] font-black text-zinc-400 uppercase tracking-[0.3em] mb-2">Global Rewards Balance</p>
                    <h2 className="text-4xl sm:text-5xl font-black text-white flex items-baseline gap-3 tabular-nums uppercase tracking-tighter">
                      {pointsBalance.toLocaleString()}
                      <span className="text-xl text-yellow-400 font-bold tracking-tight">Points</span>
                    </h2>
                    <div className="mt-6 flex flex-wrap gap-3">
                      <div className="px-3.5 py-1.5 rounded-xl bg-zinc-900/80 border border-zinc-800 flex items-center gap-2">
                        <span className="w-2 h-2 rounded-full bg-green-400 shadow-[0_0_10px_#4ade80]" />
                        <span className="text-[9px] font-black text-zinc-400 uppercase tracking-widest">Protocol Active</span>
                      </div>
                      <div className="px-3.5 py-1.5 rounded-xl bg-zinc-900/80 border border-zinc-800 flex items-center gap-2">
                        <span className="material-symbols-outlined text-sm text-yellow-400">shield</span>
                        <span className="text-[9px] font-black text-zinc-400 uppercase tracking-widest">Secure Ledger</span>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  {/* Transfer Station */}
                  <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 space-y-6 shadow-xl">
                    <div className="flex items-center gap-3 pb-4 border-b border-zinc-800/60">
                      <div className="w-10 h-10 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-blue-400">
                        <span className="material-symbols-outlined text-xl">send</span>
                      </div>
                      <div>
                        <h4 className="text-sm font-black text-white uppercase tracking-widest">Transfer Station</h4>
                        <p className="text-[10px] text-zinc-500 font-medium">Send CADONCE reward points to other verified accounts</p>
                      </div>
                    </div>

                    <div className="space-y-5">
                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Recipient Identity (Email)</label>
                        <input
                          value={transferEmail}
                          onChange={(e) => setTransferEmail(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 transition-all outline-none"
                          placeholder="user@example.com"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Transfer Amount</label>
                        <input
                          value={transferAmount}
                          onChange={(e) => setTransferAmount(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 transition-all outline-none"
                          placeholder="0.00"
                          type="number"
                        />
                      </div>
                      <button
                        type="button"
                        disabled={isProcessingWallet || !transferEmail || !transferAmount}
                        onClick={async () => {
                          setIsProcessingWallet(true);
                          try {
                            const { transferPoints } = await import('@/app/actions');
                            const res = await transferPoints(transferEmail, parseInt(transferAmount));
                            if (res.success) {
                              setPointsBalance(res.newBalance || 0);
                              setNotification({ message: 'Points transferred successfully!', type: 'success' });
                              setTransferEmail('');
                              setTransferAmount('');
                            } else {
                              setNotification({ message: res.error || 'Transfer failed', type: 'error' });
                            }
                          } catch (err: any) {
                            setNotification({ message: err.message, type: 'error' });
                          } finally {
                            setIsProcessingWallet(false);
                          }
                        }}
                        className="w-full py-3.5 rounded-xl bg-yellow-400 text-black font-black text-xs uppercase tracking-wider hover:brightness-110 active:scale-95 transition-all disabled:opacity-50 shadow-md"
                      >
                        Initiate P2P Transfer
                      </button>
                    </div>
                  </div>

                  {/* Withdrawal Terminal */}
                  <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 space-y-6 shadow-xl">
                    <div className="flex items-center gap-3 pb-4 border-b border-zinc-800/60">
                      <div className="w-10 h-10 rounded-xl bg-green-500/10 border border-green-500/20 flex items-center justify-center text-green-400">
                        <span className="material-symbols-outlined text-xl">account_balance</span>
                      </div>
                      <div>
                        <h4 className="text-sm font-black text-white uppercase tracking-widest">Withdrawal Terminal</h4>
                        <p className="text-[10px] text-zinc-500 font-medium">Convert accumulated points into liquid cash payouts</p>
                      </div>
                    </div>

                    <div className="space-y-5">
                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Withdrawal Amount</label>
                        <input
                          value={withdrawAmount}
                          onChange={(e) => setWithdrawAmount(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 transition-all outline-none"
                          placeholder="0.00"
                          type="number"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label className="text-[10px] text-zinc-400 uppercase tracking-widest font-bold ml-1">Settlement Details (Bank/UPI)</label>
                        <textarea
                          value={bankDetails}
                          onChange={(e) => setBankDetails(e.target.value)}
                          className="w-full bg-black/40 border border-zinc-800 rounded-xl px-4 py-3 text-white font-semibold text-sm focus:border-yellow-400 focus:ring-1 focus:ring-yellow-400/20 transition-all resize-none h-20 outline-none"
                          placeholder="Enter Bank details or UPI ID..."
                        />
                      </div>
                      <button
                        type="button"
                        disabled={isProcessingWallet || !withdrawAmount || !bankDetails}
                        onClick={async () => {
                          setIsProcessingWallet(true);
                          try {
                            const { requestWithdrawal } = await import('@/app/actions');
                            const res = await requestWithdrawal(parseInt(withdrawAmount), { bankDetails });
                            if (res.success) {
                              setPointsBalance(res.newBalance || 0);
                              setNotification({ message: 'Withdrawal protocol initiated!', type: 'success' });
                              setWithdrawAmount('');
                              setBankDetails('');
                            } else {
                              setNotification({ message: res.error || 'Withdrawal failed', type: 'error' });
                            }
                          } catch (err: any) {
                            setNotification({ message: err.message, type: 'error' });
                          } finally {
                            setIsProcessingWallet(false);
                          }
                        }}
                        className="w-full py-3.5 rounded-xl bg-yellow-400 text-black font-black text-xs uppercase tracking-wider hover:brightness-110 active:scale-95 transition-all disabled:opacity-50 shadow-md"
                      >
                        Request Cash Conversion
                      </button>
                    </div>
                  </div>
                </div>

                {/* PROJECT ESCROW TERMINAL */}
                <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 space-y-6 shadow-xl">
                  <div className="flex items-center justify-between pb-4 border-b border-zinc-800/60">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-xl bg-orange-400/10 border border-orange-400/20 flex items-center justify-center text-orange-400">
                        <span className="material-symbols-outlined text-xl">lock</span>
                      </div>
                      <div>
                        <h4 className="text-sm font-black text-white uppercase tracking-widest">Project Escrow Terminal</h4>
                        <p className="text-[10px] text-zinc-500 font-medium">Project funds currently held in verified platform escrow</p>
                      </div>
                    </div>
                    <span className="px-3 py-1 rounded-lg bg-orange-400/10 border border-orange-400/20 text-[10px] font-black text-orange-400 uppercase tracking-widest">
                      {[...(organizationEscrows || []), ...(designerEscrows || [])].length} SECURED
                    </span>
                  </div>

                  <div className="space-y-3">
                    {[...(organizationEscrows || []), ...(designerEscrows || [])].length === 0 ? (
                      <div className="py-10 text-center border border-dashed border-zinc-800 rounded-xl">
                        <p className="text-[10px] font-bold text-zinc-600 uppercase tracking-[0.2em]">No Active Escrows</p>
                      </div>
                    ) : (
                      [...(organizationEscrows || []), ...(designerEscrows || [])].map((escrow: any) => (
                        <div key={escrow.id} className="p-4 sm:p-5 rounded-xl bg-black/30 border border-zinc-800/60 flex items-center justify-between group hover:border-orange-400/30 transition-all duration-300">
                          <div className="flex items-center gap-4">
                            <div className="w-10 h-10 rounded-lg bg-black border border-zinc-800 flex items-center justify-center text-orange-400">
                              <span className="material-symbols-outlined text-lg">lock</span>
                            </div>
                            <div>
                              <div className="text-xs font-black text-white uppercase tracking-tight">Project #{escrow.project_id.slice(-6)}</div>
                              <div className="flex items-center gap-2 mt-0.5">
                                <div className={`w-1.5 h-1.5 rounded-full ${escrow.status === 'released' ? 'bg-green-400' : 'bg-orange-400 shadow-[0_0_8px_#fb923c]'}`} />
                                <div className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest">{escrow.status === 'released' ? 'Funds Released' : 'Held in Escrow'}</div>
                              </div>
                            </div>
                          </div>
                          <div className="text-right">
                            <div className="text-base font-black text-white">
                              {escrow.currency}{parseFloat(escrow.amount).toLocaleString()}
                            </div>
                            <div className="text-[8px] font-bold text-zinc-600 uppercase tracking-widest mt-0.5">{new Date(escrow.created_at).toLocaleDateString()}</div>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* TRANSACTION LEDGER */}
                <div className="bg-zinc-900/50 backdrop-blur-xl border border-zinc-800/80 rounded-2xl p-6 sm:p-8 space-y-6 shadow-xl">
                  <div className="flex items-center gap-3 pb-4 border-b border-zinc-800/60">
                    <div className="w-10 h-10 rounded-xl bg-purple-500/10 border border-purple-500/20 flex items-center justify-center text-purple-400">
                      <span className="material-symbols-outlined text-xl">receipt_long</span>
                    </div>
                    <div>
                      <h4 className="text-sm font-black text-white uppercase tracking-widest">Rewards Ledger</h4>
                      <p className="text-[10px] text-zinc-500 font-medium">Historical audit of your CADONCE points and conversions</p>
                    </div>
                  </div>

                  <div className="space-y-2.5 max-h-[400px] overflow-y-auto custom-scrollbar pr-1">
                    {ledger.length === 0 ? (
                      <div className="py-10 text-center border border-dashed border-zinc-800 rounded-xl">
                        <p className="text-[10px] font-bold text-zinc-600 uppercase tracking-[0.2em]">No Transactions Logged</p>
                      </div>
                    ) : (
                      ledger.map((entry) => (
                        <div key={entry.id} className="p-4 rounded-xl bg-black/30 border border-zinc-800/60 flex items-center justify-between group hover:border-purple-500/30 transition-all duration-300">
                          <div className="flex items-center gap-4">
                            <div className={`w-10 h-10 rounded-lg flex items-center justify-center border transition-all ${entry.amount > 0 ? 'bg-green-500/5 border-green-500/10 text-green-400' : 'bg-red-500/5 border-red-500/10 text-red-400'}`}>
                              <span className="material-symbols-outlined text-base">
                                {entry.type === 'earn' ? 'auto_awesome' : entry.type === 'transfer' ? 'send' : 'payments'}
                              </span>
                            </div>
                            <div>
                              <div className="text-xs font-black text-white uppercase tracking-tight">{entry.description}</div>
                              <div className="text-[9px] font-bold text-zinc-500 uppercase tracking-widest mt-0.5">{entry.type}</div>
                            </div>
                          </div>
                          <div className="text-right">
                            <div className={`text-sm font-black ${entry.amount > 0 ? 'text-green-400' : 'text-red-400'}`}>
                              {entry.amount > 0 ? '+' : ''}{entry.amount.toLocaleString()}
                            </div>
                            <div className="text-[8px] font-bold text-zinc-600 uppercase tracking-widest mt-0.5">{new Date(entry.created_at).toLocaleDateString()}</div>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}


            {/* Danger Zone */}
            <div className="pt-8 border-t border-red-500/10">
              <div className="bg-red-500/5 rounded-2xl p-6 sm:p-8 border border-red-500/20 relative overflow-hidden group">
                <div className="absolute top-0 right-0 p-6 opacity-5 group-hover:opacity-10 transition-opacity pointer-events-none">
                  <span className="material-symbols-outlined text-6xl text-red-500">dangerous</span>
                </div>

                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 relative z-10">
                  <div>
                    <h3 className="text-lg font-headline font-black text-red-400 uppercase tracking-tight mb-1">Danger Zone</h3>
                    <p className="text-xs text-neutral-400 font-medium">Irreversible Action: Permanently terminate workstation access and purge all project data.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowDeleteModal(true)}
                    className="px-6 py-3 rounded-xl bg-red-500/10 border border-red-500/30 text-[10px] font-black text-red-400 uppercase tracking-widest hover:bg-red-500 hover:text-white transition-all flex items-center justify-center gap-2 shrink-0 self-start sm:self-auto shadow-lg"
                  >
                    <span className="material-symbols-outlined text-sm">delete_forever</span>
                    Permanently Delete Account
                  </button>
                </div>
              </div>
            </div>

            {/* Global Save Action */}
            <div className="pt-6 pb-6 flex flex-col sm:flex-row items-center justify-between gap-4 border-t border-zinc-800/60 bg-zinc-900/30 p-6 rounded-2xl border">
              <div className="flex items-center gap-3 text-zinc-400">
                <div className="w-9 h-9 rounded-lg bg-yellow-400/10 flex items-center justify-center text-yellow-400 shrink-0">
                  <span className="material-symbols-outlined text-base">cloud_done</span>
                </div>
                <div>
                  <p className="text-xs font-bold text-white uppercase tracking-wider">Synchronize Workstation</p>
                  <p className="text-[10px] text-zinc-500 font-medium">All configurations and API protocols are updated instantaneously across CADONCE</p>
                </div>
              </div>
              <button
                type="submit"
                disabled={isSaving}
                className={`w-full sm:w-auto px-8 py-3.5 font-black uppercase italic tracking-tighter text-sm rounded-xl shadow-lg transition-all flex items-center justify-center gap-2 active:scale-[0.98] ${
                  isSaving
                    ? 'bg-yellow-400/20 text-yellow-400/40 cursor-wait'
                    : 'bg-yellow-400 text-black hover:brightness-110 shadow-yellow-400/20'
                }`}
              >
                <span className="material-symbols-outlined text-base">{isSaving ? 'sync' : 'done_all'}</span>
                <span>{isSaving ? 'Synchronizing...' : 'Commit Changes'}</span>
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>

        {/* Delete Confirmation Modal */}
        {showDeleteModal && (
          <div className="fixed inset-0 z-[200] flex items-center justify-center px-6">
            <div className="absolute inset-0 bg-black/80 backdrop-blur-md" onClick={() => setShowDeleteModal(false)} />
            <div className="relative w-full max-w-md bg-[#0c0a04] border border-red-500/30 rounded-[2.5rem] p-8 shadow-[0_0_100px_rgba(239,68,68,0.15)] animate-in zoom-in-95 duration-300">
              <div className="w-16 h-16 rounded-2xl bg-red-500/20 flex items-center justify-center text-red-500 mb-6 mx-auto">
                <span className="material-symbols-outlined text-4xl">warning</span>
              </div>

              <h2 className="text-2xl font-headline font-black text-white text-center uppercase tracking-tight mb-2">Are you absolutely sure?</h2>
              <p className="text-[10px] text-neutral-500 font-bold text-center uppercase tracking-widest mb-8 leading-relaxed">
                This will permanently delete your account and ALL associated data (projects, clients, and workstation settings). This action cannot be undone.
              </p>

              <div className="space-y-4">
                <div className="space-y-2">
                  <label className="text-[8px] font-black text-neutral-500 uppercase tracking-widest ml-1">Type "DELETE MY ACCOUNT" to confirm</label>
                  <input
                    value={deleteConfirmText}
                    onChange={(e) => setDeleteConfirmText(e.target.value)}
                    placeholder="DELETE MY ACCOUNT"
                    className="w-full bg-white/5 border border-white/10 rounded-2xl px-5 py-4 text-xs text-white font-mono focus:ring-1 focus:ring-red-500 outline-none transition-all uppercase"
                  />
                </div>

                <div className="flex gap-3 pt-4">
                  <button
                    onClick={() => setShowDeleteModal(false)}
                    className="flex-1 py-4 rounded-2xl bg-white/5 border border-white/10 text-[10px] font-black text-neutral-400 uppercase tracking-widest hover:bg-white/10 transition-all"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleDeleteAccount}
                    disabled={isDeleting || deleteConfirmText.toLowerCase() !== 'delete my account'}
                    className={`flex-1 py-4 rounded-2xl font-black text-[10px] uppercase tracking-widest transition-all flex items-center justify-center gap-2 ${isDeleting || deleteConfirmText.toLowerCase() !== 'delete my account'
                        ? 'bg-red-500/20 text-red-500/40 cursor-not-allowed'
                        : 'bg-red-500 text-white shadow-lg shadow-red-500/20 active:scale-95'
                      }`}
                  >
                    {isDeleting ? <span className="animate-spin material-symbols-outlined text-sm">progress_activity</span> : 'Delete Permanently'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </AuthGuard>
  );
}
