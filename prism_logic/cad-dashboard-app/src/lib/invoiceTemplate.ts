import { getTaxIdLabel } from './tax';
import { getInvoiceCurrencyDetails } from './config';

export interface BankAccountInfo {
  id?: string;
  type?: string;
  label?: string;
  paymentMode?: string;
  bankName?: string;
  holder?: string;
  value?: string; // Account Number / ID
  routing?: string; // IFSC / SWIFT / Routing / IBAN / BSB
  reference?: string;
}

function escapeHtml(val: unknown): string {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function isValidValue(val: unknown): boolean {
  if (val === null || val === undefined) return false;
  const s = String(val).trim();
  if (
    !s ||
    s.toLowerCase() === 'n/a' ||
    s.toLowerCase() === 'na' ||
    s.toLowerCase() === 'null' ||
    s.toLowerCase() === 'undefined'
  ) {
    return false;
  }
  return true;
}

function renderField(label: string, value: unknown): string {
  if (!isValidValue(value)) return '';
  return `<div><span class="label-bold">${escapeHtml(label)}</span> - ${escapeHtml(String(value).trim())}</div>`;
}

export function getRoutingCodeLabel(methodType?: string): string {
  const t = (methodType || '').toLowerCase();
  if (t.includes('usa')) return 'Routing Number';
  if (t.includes('uk')) return 'Sort Code / IBAN';
  if (t.includes('australia')) return 'BSB Code';
  if (t.includes('india')) return 'IFSC Code';
  return 'IFSC / SWIFT / Routing';
}

/**
 * Normalizes merged seller organization settings from a raw `settings` DB row or `getMySettings()` result.
 */
export function normalizeSellerOrgSettings(settingsRow: any): Record<string, any> {
  if (!settingsRow) return {};
  const rawMethods = settingsRow.payment_methods;
  const parsedMethods =
    typeof rawMethods === 'string'
      ? (() => {
          try {
            return JSON.parse(rawMethods);
          } catch {
            return [];
          }
        })()
      : Array.isArray(rawMethods)
      ? rawMethods
      : [];

  const systemConfig = parsedMethods.find((m: any) => m?.id === 'system_config') || {};

  return {
    ...systemConfig,
    organizationName:
      systemConfig.organizationName ||
      systemConfig.organization_name ||
      settingsRow.organizationName ||
      settingsRow.organization_name,
    ownerName:
      systemConfig.ownerName ||
      systemConfig.owner_name ||
      settingsRow.ownerName ||
      settingsRow.owner_name,
    registeredEmail:
      systemConfig.registeredEmail ||
      systemConfig.email ||
      settingsRow.gmailUser ||
      systemConfig.freelanceEmail ||
      settingsRow.freelanceEmail,
    whatsapp: systemConfig.whatsapp || settingsRow.whatsapp,
    orgCountry: systemConfig.orgCountry || systemConfig.country || settingsRow.country,
    orgTaxId: systemConfig.orgTaxId || settingsRow.orgTaxId,
    orgAddress: systemConfig.orgAddress || settingsRow.orgAddress,
    orgCity: systemConfig.orgCity || settingsRow.orgCity,
    orgState: systemConfig.orgState || settingsRow.orgState,
    orgPincode: systemConfig.orgPincode || settingsRow.orgPincode,
    invoiceLogoUrl:
      systemConfig.invoiceLogoUrl ||
      settingsRow.invoiceLogoUrl ||
      '',
    avatarUrl:
      systemConfig.avatar_url ||
      systemConfig.avatarUrl ||
      settingsRow.avatarUrl ||
      settingsRow.avatar_url ||
      '',
  };
}

/**
 * Extracts receiving payment / bank accounts from `settings.payment_methods`,
 * placing Bank Account entries first.
 */
export function extractReceivingAccounts(settingsRow: any): BankAccountInfo[] {
  if (!settingsRow) return [];
  const rawMethods = settingsRow.payment_methods;
  const parsedMethods =
    typeof rawMethods === 'string'
      ? (() => {
          try {
            return JSON.parse(rawMethods);
          } catch {
            return [];
          }
        })()
      : Array.isArray(rawMethods)
      ? rawMethods
      : [];

  const accounts = parsedMethods.filter(
    (m: any) =>
      m &&
      m.id !== 'system_config' &&
      (isValidValue(m.value) || isValidValue(m.bankName) || isValidValue(m.holder) || isValidValue(m.routing))
  );

  // Prioritize Bank Account entries first
  return accounts.sort((a: any, b: any) => {
    const aIsBank = String(a.type || '').toLowerCase().includes('bank account') ? 0 : 1;
    const bIsBank = String(b.type || '').toLowerCase().includes('bank account') ? 0 : 1;
    return aIsBank - bIsBank;
  });
}

export function resolveReceivingAccount(
  settingsRow: any,
  preferredBankId?: string | null
): BankAccountInfo | null {
  const accounts = extractReceivingAccounts(settingsRow);
  if (accounts.length === 0) return null;
  if (preferredBankId) {
    const matched = accounts.find((a) => String(a.id) === String(preferredBankId));
    if (matched) return matched;
  }
  return accounts[0];
}

export function extractProjectPaymentPrefs(project: any): {
  paymentMode: string | null;
  receivingBankId: string | null;
} {
  const tags = Array.isArray(project?.tags) ? project.tags : [];
  let paymentMode: string | null = null;
  let receivingBankId: string | null = null;

  for (const t of tags) {
    if (typeof t !== 'string') continue;
    if (t.startsWith('PAYMODE:')) {
      const val = t.slice('PAYMODE:'.length).trim();
      if (val) paymentMode = val;
    } else if (t.startsWith('BANKID:')) {
      const val = t.slice('BANKID:'.length).trim();
      if (val) receivingBankId = val;
    }
  }

  return { paymentMode, receivingBankId };
}

export interface RenderInvoiceHtmlParams {
  projects: any[];
  client?: any;
  orgSettings?: any;
  bankAccount?: BankAccountInfo | null;
  invoiceNo?: string;
}

export function renderInvoiceHtml({
  projects,
  client,
  orgSettings,
  bankAccount,
  invoiceNo: customInvoiceNo,
}: RenderInvoiceHtmlParams): string {
  const list = Array.isArray(projects) && projects.length > 0 ? projects : [{}];
  const primaryProject = list[0] || {};
  const isSingle = list.length === 1;

  const curr = getInvoiceCurrencyDetails(primaryProject.revenueCurrency);
  const dateObj = new Date();
  const invoiceDate = dateObj.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });

  const invoiceNo =
    customInvoiceNo ||
    (isSingle
      ? primaryProject.orderId ||
        `M${primaryProject.id ? primaryProject.id.toString().slice(0, 5).padStart(5, '0') : '10001'}`
      : `INV-${dateObj.getFullYear().toString().slice(-2)}${String(dateObj.getMonth() + 1).padStart(2, '0')}${String(dateObj.getDate()).padStart(2, '0')}`);

  // Buyer Details (Client)
  const cName = client?.name || primaryProject.client || '';
  const cCompany =
    client?.companyName ||
    (client?.name !== primaryProject.client ? primaryProject.client : '') ||
    '';
  const cEmail = client?.email || primaryProject.client_email || '';
  const cCountry = client?.country || '';
  const cTaxId = client?.taxId || client?.abn || '';
  const cPhone = client?.mobile || client?.phone || '';
  const cAddress = client?.address || '';
  const cCity = client?.city || '';
  const cZip = client?.pincode || client?.zipCode || client?.zip || '';
  const cState = client?.state || '';
  const buyerTaxIdLabel = getTaxIdLabel(cCountry);

  // Seller Details (Organization)
  const orgName =
    orgSettings?.ownerName ||
    orgSettings?.owner_name ||
    'Saloar Hussain Anwar Ali Shaikh';
  const orgCompany =
    orgSettings?.organizationName || orgSettings?.organization_name || 'Minecom';
  const orgEmail =
    orgSettings?.registeredEmail ||
    orgSettings?.email ||
    orgSettings?.gmailUser ||
    orgSettings?.freelanceEmail ||
    'saloarhussain@icloud.com';
  const orgPhone = orgSettings?.whatsapp || '+91 9975788318';

  const orgCountry = orgSettings?.orgCountry || orgSettings?.country || 'India';
  const orgTaxId = orgSettings?.orgTaxId || '27JIQPS4070B2ZU';
  const orgAddress = orgSettings?.orgAddress || '301 Ashiyana Lake View';
  const orgCity = orgSettings?.orgCity || 'Palghar';
  const orgState = orgSettings?.orgState || 'Maharashtra';
  const orgPincode = orgSettings?.orgPincode || '401203';
  const sellerTaxIdLabel = getTaxIdLabel(orgCountry);

  // Line items calculation
  let totalNumeric = 0;
  let totalPaidNumeric = 0;

  const lineRowsHtml = list
    .map((proj) => {
      const amt = parseFloat(proj.revenue || '0') || 0;
      const normStatus = String(proj.paymentStatus || 'Unpaid').toLowerCase();
      const isFullyPaid =
        normStatus === 'paid' ||
        normStatus === 'funds released' ||
        normStatus === 'escrow released';
      const paidAmt =
        isFullyPaid && (parseFloat(proj.paidAmount || '0') || 0) === 0
          ? amt
          : parseFloat(proj.paidAmount || '0') || 0;

      totalNumeric += amt;
      totalPaidNumeric += paidAmt;

      const formattedAmt = amt.toLocaleString('en-US', {
        minimumFractionDigits: amt % 1 === 0 ? 0 : 2,
        maximumFractionDigits: 2,
      });

      return `
        <tr>
          <td style="border-left: none;">3D Jewellery CAD Design Work - ${escapeHtml(proj.title || 'Design Service')}</td>
          <td>998391</td>
          <td>1</td>
          <td>${escapeHtml(curr.symbol)}${formattedAmt}</td>
          <td style="border-right: none;">${escapeHtml(curr.symbol)}${formattedAmt}</td>
        </tr>
      `;
    })
    .join('');

  const formattedTotal = totalNumeric.toLocaleString('en-US', {
    minimumFractionDigits: totalNumeric % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  });

  const formattedPaid = totalPaidNumeric.toLocaleString('en-US', {
    minimumFractionDigits: totalPaidNumeric % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  });

  const balanceNumeric = Math.max(0, totalNumeric - totalPaidNumeric);
  const formattedBalance = balanceNumeric.toLocaleString('en-US', {
    minimumFractionDigits: balanceNumeric % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  });

  // Seller Receiving Bank Account Details
  const hasBankInfo =
    bankAccount &&
    (isValidValue(bankAccount.bankName) ||
      isValidValue(bankAccount.holder) ||
      isValidValue(bankAccount.value) ||
      isValidValue(bankAccount.routing) ||
      isValidValue(bankAccount.paymentMode) ||
      isValidValue(bankAccount.type));

  const isBankType =
    !bankAccount?.type || bankAccount.type.toLowerCase().includes('bank');
  const routingLabel = getRoutingCodeLabel(bankAccount?.type);
  const rawPaymentMode = bankAccount?.paymentMode?.trim() || '';
  const isPrivateLabelLeaked =
    Boolean(bankAccount?.label) &&
    rawPaymentMode.toLowerCase() === String(bankAccount?.label).trim().toLowerCase();
  const channelDisplay =
    (!isPrivateLabelLeaked && rawPaymentMode) ||
    (isBankType ? 'Direct Bank Transfer' : bankAccount?.type || 'Direct Bank Transfer');

  const bankFieldsHtml = hasBankInfo
    ? [
        renderField('Payment Mode', channelDisplay),
        renderField('Bank Name', bankAccount?.bankName),
        renderField('Account Holder', bankAccount?.holder),
        renderField(isBankType ? 'Account Number' : 'Account / Wallet ID', bankAccount?.value),
        renderField(routingLabel, bankAccount?.routing),
        renderField('Funds Received', totalPaidNumeric > 0 ? `${curr.symbol}${formattedPaid} ${curr.code}` : ''),
        renderField('Balance Due', balanceNumeric > 0 && totalPaidNumeric > 0 ? `${curr.symbol}${formattedBalance} ${curr.code}` : ''),
        renderField('Reference', bankAccount?.reference),
      ]
        .filter(Boolean)
        .join('')
    : `<div class="bank-empty">No receiving bank account configured. Add your bank accounts in Settings &rarr; Payment Methods or enter one above.</div>`;

  const brandName = String(orgCompany || 'MINECOM').trim();
  const brandInitial = brandName.charAt(0).toUpperCase() || 'M';
  const invoiceLogoUrl = isValidValue(orgSettings?.invoiceLogoUrl)
    ? String(orgSettings.invoiceLogoUrl).trim()
    : '';
  const avatarLogoUrl = isValidValue(orgSettings?.avatarUrl || orgSettings?.avatar_url)
    ? String(orgSettings.avatarUrl || orgSettings.avatar_url).trim()
    : '';

  const sourceRef =
    primaryProject.source_ref ||
    (Array.isArray(primaryProject.tags)
      ? primaryProject.tags.find((t: string) => t.startsWith('REF:'))?.replace('REF:', '')
      : '');

  return `
  <!DOCTYPE html>
  <html>
  <head>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
    <style>
      * {
        -webkit-print-color-adjust: exact !important;
        print-color-adjust: exact !important;
      }
      body { font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background: #fff; color: #000; margin: 0; padding: 0; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      .container { max-width: 800px; margin: 0 auto; background: #fff; padding: 40px; box-sizing: border-box; }
      
      /* Header */
      .header-container { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 30px; }
      .header-left { flex: 1; }
      .header-title { font-size: 36px; font-weight: bold; margin: 0 0 40px 0; text-align: center; }
      .invoice-meta { font-size: 16px; font-weight: bold; line-height: 1.5; margin-bottom: 5px; }
      .header-right { text-align: right; }
      .logo { display: inline-flex; align-items: center; font-size: 28px; font-weight: 900; color: #f29c1f; letter-spacing: 1px; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      .logo-icon { display: inline-flex; justify-content: center; align-items: center; width: 36px; height: 36px; background-color: #f29c1f !important; color: white !important; border-radius: 50%; font-size: 24px; margin-right: 10px; font-weight: bold; line-height: 1; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      .invoice-logo-img { max-height: 60px; max-width: 220px; width: auto; height: auto; object-fit: contain; display: block; margin-left: auto; }
      .invoice-logo-avatar { width: 38px; height: 38px; border-radius: 8px; object-fit: contain; margin-right: 10px; }

      /* Two Columns (Seller / Buyer) */
      .address-container { display: flex; border: 1px solid #e0e0e0; margin-bottom: 30px; }
      .col { flex: 1; border-right: 1px solid #e0e0e0; }
      .col:last-child { border-right: none; }
      .col-header { background-color: #fcae3f !important; color: white !important; padding: 10px 20px; font-weight: bold; font-size: 17px; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      .col-body { padding: 18px 20px; font-size: 14px; line-height: 1.8; }
      .col-body div { margin-bottom: 4px; }
      .label-bold { font-weight: bold; }

      /* Bank Details Card */
      .bank-container { border: 1px solid #e0e0e0; margin-top: 24px; }
      .bank-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 24px; padding: 18px 20px; font-size: 14px; line-height: 1.8; }
      .bank-empty { padding: 16px 20px; font-size: 13px; color: #666; font-style: italic; }

      /* Responsive Rules */
      @media (max-width: 600px) {
        .container { padding: 15px; }
        .header-container { flex-direction: column; gap: 15px; }
        .header-right { text-align: left; }
        .address-container { flex-direction: column; }
        .col { border-right: none; border-bottom: 1px solid #e0e0e0; }
        .col:last-child { border-bottom: none; }
        .col-header { padding: 8px 15px; font-size: 16px; }
        .col-body { padding: 15px; font-size: 12px; }
        .bank-grid { grid-template-columns: 1fr; padding: 15px; font-size: 12px; }
        th, td { padding: 8px 10px !important; font-size: 11px !important; }
      }

      /* Print Specific Rules */
      @media print {
        * {
          -webkit-print-color-adjust: exact !important;
          print-color-adjust: exact !important;
        }
        body {
          -webkit-print-color-adjust: exact !important;
          print-color-adjust: exact !important;
        }
        .col-header, th, .bg-orange {
          background-color: #fcae3f !important;
          color: white !important;
          -webkit-print-color-adjust: exact !important;
          print-color-adjust: exact !important;
        }
        .logo-icon {
          background-color: #f29c1f !important;
          color: white !important;
          -webkit-print-color-adjust: exact !important;
          print-color-adjust: exact !important;
        }
        .logo {
          color: #f29c1f !important;
          -webkit-print-color-adjust: exact !important;
          print-color-adjust: exact !important;
        }
      }

      /* Items Table */
      table { width: 100%; border-collapse: collapse; margin-bottom: 24px; }
      th { background-color: #fcae3f !important; color: white !important; text-align: left; padding: 10px 15px; font-weight: bold; font-size: 15px; border-right: 1px solid white; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      th:last-child { border-right: none; }
      td { padding: 12px 15px; border: 1px solid #e0e0e0; font-size: 14px; }
      td.no-border-x { border-left: none; border-right: none; }
      
      /* Totals */
      .bg-orange { background-color: #fcae3f !important; color: white !important; font-weight: bold; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      .bold-td { font-weight: bold; }
    </style>
  </head>
  <body>
    <div class="container">
      <h1 class="header-title">Invoice</h1>
      
      <div class="header-container">
        <div class="header-left">
          ${isSingle && (primaryProject.status?.toLowerCase() === 'cancelled' || primaryProject.cancelled_at) ? `
            <div style="display: inline-block; padding: 4px 10px; background: #fee2e2; border: 1px solid #ef4444; color: #b91c1c; font-weight: bold; border-radius: 4px; font-size: 11px; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px;">
              ⚠ CANCELLED INVOICE ${primaryProject.cancellation_reason ? `— ${escapeHtml(primaryProject.cancellation_reason)}` : ''}
            </div>
          ` : ''}
          <div class="invoice-meta">INVOICE NO - ${escapeHtml(invoiceNo)}</div>
          ${isSingle && sourceRef ? `
            <div class="invoice-meta" style="font-size: 13px; font-weight: normal; color: #666; margin-bottom: 4px;">
              Ref: ${escapeHtml(sourceRef)}
            </div>
          ` : ''}
          <div class="invoice-meta">INVOICE DATE - ${escapeHtml(invoiceDate)}</div>
        </div>
        <div class="header-right">
          ${invoiceLogoUrl ? `
            <img src="${escapeHtml(invoiceLogoUrl)}" alt="${escapeHtml(brandName)}" class="invoice-logo-img" />
          ` : avatarLogoUrl ? `
            <div class="logo">
              <img src="${escapeHtml(avatarLogoUrl)}" alt="${escapeHtml(brandName)}" class="invoice-logo-avatar" /> ${escapeHtml(brandName.toUpperCase())}
            </div>
          ` : `
            <div class="logo">
              <div class="logo-icon">${escapeHtml(brandInitial)}</div> ${escapeHtml(brandName.toUpperCase())}
            </div>
          `}
        </div>
      </div>

      <div class="address-container">
        <div class="col">
          <div class="col-header">Seller Details (From)</div>
          <div class="col-body">
            ${renderField('Country', orgCountry)}
            ${renderField('Name', orgName)}
            ${renderField('Company', orgCompany)}
            ${renderField(sellerTaxIdLabel, orgTaxId)}
            ${renderField('Email', orgEmail)}
            ${renderField('Ph No', orgPhone)}
            ${renderField('Address', orgAddress)}
            ${renderField('City', orgCity)}
            ${renderField('Pincode', orgPincode)}
            ${renderField('State', orgState)}
          </div>
        </div>
        <div class="col">
          <div class="col-header">Buyer Details (To)</div>
          <div class="col-body">
            ${renderField('Country', cCountry)}
            ${renderField('Name', cName)}
            ${renderField('Company', cCompany)}
            ${renderField(buyerTaxIdLabel, cTaxId)}
            ${renderField('Email', cEmail)}
            ${renderField('Ph No', cPhone)}
            ${renderField('Address', cAddress)}
            ${renderField('City', cCity)}
            ${renderField('State', cState)}
            ${renderField('Zip code', cZip)}
          </div>
        </div>
      </div>

      <table>
        <thead>
          <tr>
            <th style="width: 40%">Description</th>
            <th>SAC Code</th>
            <th>Qty</th>
            <th>Rate (${escapeHtml(curr.code)})</th>
            <th>Total (${escapeHtml(curr.code)})</th>
          </tr>
        </thead>
        <tbody>
          ${lineRowsHtml}
          <tr>
            <td class="bold-td" style="border-left: none;">Subtotal</td>
            <td class="no-border-x"></td>
            <td class="no-border-x"></td>
            <td class="no-border-x"></td>
            <td class="bold-td" style="border-right: none;">${escapeHtml(curr.symbol)}${formattedTotal} ${escapeHtml(curr.code)}</td>
          </tr>
          <tr>
            <td class="bold-td" style="border-left: none;">GST (0% - Export)</td>
            <td class="no-border-x"></td>
            <td class="no-border-x"></td>
            <td class="no-border-x"></td>
            <td class="bold-td" style="border-right: none;">${escapeHtml(curr.symbol)}0</td>
          </tr>
          <tr>
            <td class="bold-td" style="border-left: none; border-bottom: none;">Total Amount</td>
            <td style="border: none;"></td>
            <td style="border: none;"></td>
            <td style="border: none;"></td>
            <td class="bg-orange" style="border-right: none; border-bottom: none;">${escapeHtml(curr.symbol)}${formattedTotal} ${escapeHtml(curr.code)}</td>
          </tr>
        </tbody>
      </table>

      <div class="bank-container">
        <div class="col-header">Seller Bank Account Details (Funds Receiving Account)</div>
        ${hasBankInfo ? `<div class="bank-grid">${bankFieldsHtml}</div>` : bankFieldsHtml}
      </div>
    </div>
  </body>
  </html>
  `;
}
