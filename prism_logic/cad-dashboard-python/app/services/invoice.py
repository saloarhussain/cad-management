import html
import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from app.services.currency import get_invoice_currency_details, parse_numeric_amount
from app.services.tax import get_tax_id_label


def _is_valid(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip()
    return bool(s) and s.lower() not in {"n/a", "na", "null", "undefined"}


def _render_field(label: str, val: Any) -> str:
    if not _is_valid(val):
        return ""
    return f'<div><span class="label-bold">{html.escape(label)}</span> - {html.escape(str(val).strip())}</div>'


def _parse_payment_methods(settings_row: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not settings_row:
        return []
    raw = settings_row.get("payment_methods")
    if isinstance(raw, list):
        return [m for m in raw if isinstance(m, dict)]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return [m for m in parsed if isinstance(m, dict)] if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def normalize_seller_org_settings(settings_row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not settings_row:
        return {}
    methods = _parse_payment_methods(settings_row)
    sys_cfg = next((m for m in methods if m.get("id") == "system_config"), {})
    merged = {**sys_cfg}
    merged["organizationName"] = (
        sys_cfg.get("organizationName")
        or sys_cfg.get("organization_name")
        or settings_row.get("organizationName")
        or settings_row.get("organization_name")
    )
    merged["ownerName"] = (
        sys_cfg.get("ownerName")
        or sys_cfg.get("owner_name")
        or settings_row.get("ownerName")
        or settings_row.get("owner_name")
    )
    merged["registeredEmail"] = (
        sys_cfg.get("registeredEmail")
        or sys_cfg.get("email")
        or settings_row.get("gmailUser")
        or sys_cfg.get("freelanceEmail")
        or settings_row.get("freelanceEmail")
    )
    merged["whatsapp"] = sys_cfg.get("whatsapp") or settings_row.get("whatsapp")
    merged["orgCountry"] = sys_cfg.get("orgCountry") or sys_cfg.get("country") or settings_row.get("country")
    merged["orgTaxId"] = sys_cfg.get("orgTaxId") or settings_row.get("orgTaxId")
    merged["orgAddress"] = sys_cfg.get("orgAddress") or settings_row.get("orgAddress")
    merged["orgCity"] = sys_cfg.get("orgCity") or settings_row.get("orgCity")
    merged["orgState"] = sys_cfg.get("orgState") or settings_row.get("orgState")
    merged["orgPincode"] = sys_cfg.get("orgPincode") or settings_row.get("orgPincode")
    merged["invoiceLogoUrl"] = sys_cfg.get("invoiceLogoUrl") or settings_row.get("invoiceLogoUrl") or ""
    merged["avatarUrl"] = sys_cfg.get("avatar_url") or sys_cfg.get("avatarUrl") or settings_row.get("avatar_url") or ""
    merged["pointsBalance"] = sys_cfg.get("pointsBalance") or settings_row.get("points_balance") or 0
    return merged


def extract_receiving_accounts(settings_row: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    methods = _parse_payment_methods(settings_row)
    accounts = [
        m
        for m in methods
        if m.get("id") != "system_config"
        and (_is_valid(m.get("value")) or _is_valid(m.get("bankName")) or _is_valid(m.get("holder")) or _is_valid(m.get("routing")))
    ]
    accounts.sort(key=lambda a: 0 if "bank account" in str(a.get("type") or "").lower() else 1)
    return accounts


def resolve_receiving_account(settings_row: Optional[Dict[str, Any]], preferred_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    accounts = extract_receiving_accounts(settings_row)
    if not accounts:
        return None
    if preferred_id:
        for acc in accounts:
            if str(acc.get("id")) == str(preferred_id):
                return acc
    return accounts[0]


def extract_project_payment_prefs(project: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    tags = project.get("tags") or []
    pay_mode = None
    bank_id = None
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, str):
                if t.startswith("PAYMODE:"):
                    pay_mode = t[len("PAYMODE:") :].strip() or None
                elif t.startswith("BANKID:"):
                    bank_id = t[len("BANKID:") :].strip() or None
    return pay_mode, bank_id


def get_routing_code_label(method_type: Optional[str]) -> str:
    t = (method_type or "").lower()
    if "usa" in t:
        return "Routing Number"
    if "uk" in t:
        return "Sort Code / IBAN"
    if "australia" in t:
        return "BSB Code"
    if "india" in t:
        return "IFSC Code"
    return "IFSC / SWIFT / Routing"


def _fmt_amt(val: float) -> str:
    if val % 1 == 0:
        return f"{int(val):,}"
    return f"{val:,.2f}"


def render_invoice_html(
    *,
    projects: List[Dict[str, Any]],
    client: Optional[Dict[str, Any]] = None,
    org_settings: Optional[Dict[str, Any]] = None,
    bank_account: Optional[Dict[str, Any]] = None,
    invoice_no: Optional[str] = None,
    auto_print: bool = False,
) -> str:
    proj_list = projects if projects else [{}]
    primary = proj_list[0] or {}
    is_single = len(proj_list) == 1

    curr = get_invoice_currency_details(primary.get("revenueCurrency"))
    now = datetime.now()
    invoice_date = now.strftime("%d %B %Y").lstrip("0")

    if invoice_no:
        inv_no = invoice_no
    elif is_single:
        inv_no = primary.get("orderId") or f"M{str(primary.get('id') or '10001')[:5].zfill(5)}"
    else:
        inv_no = f"INV-{now.strftime('%y%m%d')}"

    client = client or {}
    org_settings = org_settings or {}

    c_name = client.get("name") or primary.get("client") or ""
    c_company = client.get("companyName") or (primary.get("client") if client.get("name") != primary.get("client") else "") or ""
    c_email = client.get("email") or primary.get("client_email") or ""
    c_country = client.get("country") or ""
    c_tax_id = client.get("taxId") or client.get("abn") or ""
    c_phone = client.get("mobile") or client.get("phone") or ""
    c_address = client.get("address") or ""
    c_city = client.get("city") or ""
    c_zip = client.get("pincode") or client.get("zipCode") or client.get("zip") or ""
    c_state = client.get("state") or ""
    buyer_tax_label = get_tax_id_label(c_country)

    org_name = org_settings.get("ownerName") or org_settings.get("owner_name") or "Saloar Hussain Anwar Ali Shaikh"
    org_company = org_settings.get("organizationName") or org_settings.get("organization_name") or "Minecom"
    org_email = (
        org_settings.get("registeredEmail")
        or org_settings.get("email")
        or org_settings.get("gmailUser")
        or org_settings.get("freelanceEmail")
        or "saloarhussain@icloud.com"
    )
    org_phone = org_settings.get("whatsapp") or "+91 9975788318"
    org_country = org_settings.get("orgCountry") or org_settings.get("country") or "India"
    org_tax_id = org_settings.get("orgTaxId") or "27JIQPS4070B2ZU"
    org_address = org_settings.get("orgAddress") or "301 Ashiyana Lake View"
    org_city = org_settings.get("orgCity") or "Palghar"
    org_state = org_settings.get("orgState") or "Maharashtra"
    org_pincode = org_settings.get("orgPincode") or "401203"
    seller_tax_label = get_tax_id_label(org_country)

    total_numeric = 0.0
    total_paid = 0.0
    rows_html = []
    for proj in proj_list:
        amt = parse_numeric_amount(proj.get("revenue"))
        norm_status = str(proj.get("paymentStatus") or "Unpaid").lower()
        is_fully_paid = norm_status in {"paid", "funds released", "escrow released"}
        raw_paid = parse_numeric_amount(proj.get("paidAmount"))
        paid_amt = amt if (is_fully_paid and raw_paid == 0) else raw_paid
        total_numeric += amt
        total_paid += paid_amt
        fmt_amt = _fmt_amt(amt)
        title = html.escape(str(proj.get("title") or "Design Service"))
        sym = html.escape(curr["symbol"])
        rows_html.append(
            f"""
            <tr>
              <td style="border-left: none;">3D Jewellery CAD Design Work - {title}</td>
              <td>998391</td>
              <td>1</td>
              <td>{sym}{fmt_amt}</td>
              <td style="border-right: none;">{sym}{fmt_amt}</td>
            </tr>
            """
        )

    formatted_total = _fmt_amt(total_numeric)
    formatted_paid = _fmt_amt(total_paid)
    balance = max(0.0, total_numeric - total_paid)
    formatted_balance = _fmt_amt(balance)

    has_bank = bool(
        bank_account
        and any(
            _is_valid(bank_account.get(k))
            for k in ("bankName", "holder", "value", "routing", "paymentMode", "type")
        )
    )
    if has_bank and bank_account:
        is_bank_type = not bank_account.get("type") or "bank" in str(bank_account.get("type")).lower()
        routing_label = get_routing_code_label(bank_account.get("type"))
        raw_pm = str(bank_account.get("paymentMode") or "").strip()
        label_str = str(bank_account.get("label") or "").strip()
        leaked = bool(label_str) and raw_pm.lower() == label_str.lower()
        channel = (raw_pm if not leaked and raw_pm else None) or (
            "Direct Bank Transfer" if is_bank_type else str(bank_account.get("type") or "Direct Bank Transfer")
        )
        bank_fields = "".join(
            filter(
                None,
                [
                    _render_field("Payment Mode", channel),
                    _render_field("Bank Name", bank_account.get("bankName")),
                    _render_field("Account Holder", bank_account.get("holder")),
                    _render_field("Account Number" if is_bank_type else "Account / Wallet ID", bank_account.get("value")),
                    _render_field(routing_label, bank_account.get("routing")),
                    _render_field("Funds Received", f"{curr['symbol']}{formatted_paid} {curr['code']}" if total_paid > 0 else ""),
                    _render_field(
                        "Balance Due",
                        f"{curr['symbol']}{formatted_balance} {curr['code']}" if (balance > 0 and total_paid > 0) else "",
                    ),
                    _render_field("Reference", bank_account.get("reference")),
                ],
            )
        )
        bank_section = f'<div class="bank-grid">{bank_fields}</div>'
    else:
        bank_section = '<div class="bank-empty">No receiving bank account configured. Add your bank accounts in Settings &rarr; Payment Methods or enter one above.</div>'

    brand_name = str(org_company or "MINECOM").strip()
    brand_initial = brand_name[:1].upper() or "M"
    inv_logo = str(org_settings.get("invoiceLogoUrl") or "").strip() if _is_valid(org_settings.get("invoiceLogoUrl")) else ""
    av_logo = str(org_settings.get("avatarUrl") or "").strip() if _is_valid(org_settings.get("avatarUrl")) else ""

    if inv_logo:
        brand_html = f'<img src="{html.escape(inv_logo)}" alt="{html.escape(brand_name)}" class="invoice-logo-img" />'
    elif av_logo:
        brand_html = f'<div class="logo"><img src="{html.escape(av_logo)}" alt="{html.escape(brand_name)}" class="invoice-logo-avatar" /> {html.escape(brand_name.upper())}</div>'
    else:
        brand_html = f'<div class="logo"><div class="logo-icon">{html.escape(brand_initial)}</div> {html.escape(brand_name.upper())}</div>'

    cancelled_banner = ""
    if is_single and (str(primary.get("status") or "").lower() == "cancelled" or primary.get("cancelled_at")):
        reason = f" — {html.escape(str(primary.get('cancellation_reason')))}" if primary.get("cancellation_reason") else ""
        cancelled_banner = f'<div style="display: inline-block; padding: 4px 10px; background: #fee2e2; border: 1px solid #ef4444; color: #b91c1c; font-weight: bold; border-radius: 4px; font-size: 11px; margin-bottom: 8px; text-transform: uppercase;">&#9888; CANCELLED INVOICE{reason}</div>'

    source_ref = primary.get("source_ref") or ""
    if not source_ref and isinstance(primary.get("tags"), list):
        for t in primary["tags"]:
            if isinstance(t, str) and t.startswith("REF:"):
                source_ref = t[len("REF:") :].strip()
                break
    ref_html = (
        f'<div class="invoice-meta" style="font-size: 13px; font-weight: normal; color: #666; margin-bottom: 4px;">Ref: {html.escape(str(source_ref))}</div>'
        if is_single and source_ref
        else ""
    )

    seller_fields = "".join(
        [
            _render_field("Country", org_country),
            _render_field("Name", org_name),
            _render_field("Company", org_company),
            _render_field(seller_tax_label, org_tax_id),
            _render_field("Email", org_email),
            _render_field("Ph No", org_phone),
            _render_field("Address", org_address),
            _render_field("City", org_city),
            _render_field("Pincode", org_pincode),
            _render_field("State", org_state),
        ]
    )
    buyer_fields = "".join(
        [
            _render_field("Country", c_country),
            _render_field("Name", c_name),
            _render_field("Company", c_company),
            _render_field(buyer_tax_label, c_tax_id),
            _render_field("Email", c_email),
            _render_field("Ph No", c_phone),
            _render_field("Address", c_address),
            _render_field("City", c_city),
            _render_field("State", c_state),
            _render_field("Zip code", c_zip),
        ]
    )

    print_script = "<script>window.addEventListener('load', function() { if (typeof fitInvoiceToScreen === 'function') fitInvoiceToScreen(); if (typeof fitPrintToOnePage === 'function') fitPrintToOnePage(); window.print(); });</script>" if auto_print else ""

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <style>
    @page {{ size: A4 portrait; margin: 0; }}
    * {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; box-sizing: border-box; }}
    html, body {{ background: #fff; color: #000; margin: 0; padding: 0; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; overflow-x: hidden; }}
    .invoice-viewport {{ width: 100%; display: block; overflow: hidden; background: #fff; }}
    .container {{ width: 800px; min-width: 800px; background: #fff; padding: 40px; margin: 0 auto; }}
    .header-container {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 30px; }}
    .header-left {{ flex: 1; }}
    .header-title {{ font-size: 36px; font-weight: bold; margin: 0 0 40px 0; text-align: center; }}
    .invoice-meta {{ font-size: 16px; font-weight: bold; line-height: 1.5; margin-bottom: 5px; }}
    .header-right {{ text-align: right; }}
    .logo {{ display: inline-flex; align-items: center; font-size: 28px; font-weight: 900; color: #f29c1f; letter-spacing: 1px; }}
    .logo-icon {{ display: inline-flex; justify-content: center; align-items: center; width: 36px; height: 36px; background-color: #f29c1f !important; color: white !important; border-radius: 50%; font-size: 24px; margin-right: 10px; font-weight: bold; }}
    .invoice-logo-img {{ max-height: 60px; max-width: 220px; width: auto; height: auto; object-fit: contain; display: block; margin-left: auto; }}
    .invoice-logo-avatar {{ width: 38px; height: 38px; border-radius: 8px; object-fit: contain; margin-right: 10px; }}
    .address-container {{ display: flex; border: 1px solid #e0e0e0; margin-bottom: 30px; }}
    .col {{ flex: 1; border-right: 1px solid #e0e0e0; }}
    .col:last-child {{ border-right: none; }}
    .col-header {{ background-color: #fcae3f !important; color: white !important; padding: 10px 20px; font-weight: bold; font-size: 17px; }}
    .col-body {{ padding: 18px 20px; font-size: 14px; line-height: 1.8; }}
    .col-body div {{ margin-bottom: 4px; }}
    .label-bold {{ font-weight: bold; }}
    .bank-container {{ border: 1px solid #e0e0e0; margin-top: 24px; }}
    .bank-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 24px; padding: 18px 20px; font-size: 14px; line-height: 1.8; }}
    .bank-empty {{ padding: 16px 20px; font-size: 13px; color: #666; font-style: italic; }}
    table {{ width: 100%; border-collapse: collapse; margin-bottom: 24px; }}
    th {{ background-color: #fcae3f !important; color: white !important; text-align: left; padding: 10px 15px; font-weight: bold; font-size: 15px; border-right: 1px solid white; }}
    th:last-child {{ border-right: none; }}
    td {{ padding: 12px 15px; border: 1px solid #e0e0e0; font-size: 14px; }}
    td.no-border-x {{ border-left: none; border-right: none; }}
    .bg-orange {{ background-color: #fcae3f !important; color: white !important; font-weight: bold; }}
    .bold-td {{ font-weight: bold; }}
    @media print {{
      html, body {{ width: 210mm; height: 297mm; overflow: hidden !important; }}
      #invoice-viewport {{ height: auto !important; display: block !important; overflow: visible !important; }}
      #invoice-sheet {{ width: 794px !important; min-width: 0 !important; padding: 26px 34px !important; margin: 0 auto !important; }}
      .header-title {{ font-size: 32px !important; margin-bottom: 22px !important; }}
      .header-container {{ margin-bottom: 20px !important; }}
      .address-container {{ margin-bottom: 20px !important; break-inside: avoid; }}
      .col-header {{ padding: 8px 16px !important; font-size: 15px !important; }}
      .col-body {{ padding: 12px 16px !important; font-size: 13px !important; line-height: 1.55 !important; }}
      .col-body div {{ margin-bottom: 2px !important; }}
      table {{ margin-bottom: 16px !important; }}
      th {{ padding: 8px 12px !important; font-size: 14px !important; }}
      td {{ padding: 9px 12px !important; font-size: 13px !important; }}
      .bank-container {{ margin-top: 14px !important; break-inside: avoid; }}
      .bank-grid {{ padding: 12px 16px !important; font-size: 13px !important; line-height: 1.55 !important; gap: 4px 20px !important; }}
    }}
  </style>
</head>
<body>
  <div id="invoice-viewport" class="invoice-viewport">
  <div id="invoice-sheet" class="container">
    <h1 class="header-title">Invoice</h1>
    <div class="header-container">
      <div class="header-left">
        {cancelled_banner}
        <div class="invoice-meta">INVOICE NO - {html.escape(str(inv_no))}</div>
        {ref_html}
        <div class="invoice-meta">INVOICE DATE - {html.escape(invoice_date)}</div>
      </div>
      <div class="header-right">{brand_html}</div>
    </div>
    <div class="address-container">
      <div class="col">
        <div class="col-header">Seller Details (From)</div>
        <div class="col-body">{seller_fields}</div>
      </div>
      <div class="col">
        <div class="col-header">Buyer Details (To)</div>
        <div class="col-body">{buyer_fields}</div>
      </div>
    </div>
    <table>
      <thead>
        <tr>
          <th style="width: 40%">Description</th>
          <th>SAC Code</th>
          <th>Qty</th>
          <th>Rate ({html.escape(curr['code'])})</th>
          <th>Total ({html.escape(curr['code'])})</th>
        </tr>
      </thead>
      <tbody>
        {''.join(rows_html)}
        <tr>
          <td class="bold-td" style="border-left: none;">Subtotal</td>
          <td class="no-border-x"></td>
          <td class="no-border-x"></td>
          <td class="no-border-x"></td>
          <td class="bold-td" style="border-right: none;">{html.escape(curr['symbol'])}{formatted_total} {html.escape(curr['code'])}</td>
        </tr>
        <tr>
          <td class="bold-td" style="border-left: none;">GST (0% - Export)</td>
          <td class="no-border-x"></td>
          <td class="no-border-x"></td>
          <td class="no-border-x"></td>
          <td class="bold-td" style="border-right: none;">{html.escape(curr['symbol'])}0</td>
        </tr>
        <tr>
          <td class="bold-td" style="border-left: none; border-bottom: none;">Total Amount</td>
          <td style="border: none;"></td>
          <td style="border: none;"></td>
          <td style="border: none;"></td>
          <td class="bg-orange" style="border-right: none; border-bottom: none;">{html.escape(curr['symbol'])}{formatted_total} {html.escape(curr['code'])}</td>
        </tr>
      </tbody>
    </table>
    <div class="bank-container">
      <div class="col-header">Seller Bank Account Details (Funds Receiving Account)</div>
      {bank_section}
    </div>
  </div>
  </div>
  <script>
    var _lastAvail = -1;
    function fitInvoiceToScreen(force) {{
      var sheet = document.getElementById('invoice-sheet');
      var wrap = document.getElementById('invoice-viewport');
      if (!sheet || !wrap) return;
      var avail = document.documentElement.clientWidth || window.innerWidth;
      if (!force && avail === _lastAvail) return;
      _lastAvail = avail;
      sheet.style.transform = 'none';
      wrap.style.height = 'auto';
      if (avail > 0 && avail < 800) {{
        var scale = avail / 800;
        var naturalHeight = sheet.scrollHeight || sheet.offsetHeight;
        sheet.style.margin = '0';
        sheet.style.transform = 'scale(' + scale + ')';
        sheet.style.transformOrigin = 'top left';
        wrap.style.height = Math.ceil(naturalHeight * scale) + 'px';
      }} else {{
        sheet.style.margin = '0 auto';
        sheet.style.transform = 'none';
        wrap.style.height = 'auto';
      }}
    }}
    function fitPrintToOnePage() {{
      var sheet = document.getElementById('invoice-sheet');
      var wrap = document.getElementById('invoice-viewport');
      if (!sheet || !wrap) return;
      sheet.style.margin = '0 auto';
      sheet.style.transform = 'none';
      wrap.style.height = 'auto';
      var a4MaxHeight = 1090;
      if (sheet.scrollHeight > a4MaxHeight) {{
        var pScale = a4MaxHeight / sheet.scrollHeight;
        sheet.style.transform = 'scale(' + pScale + ')';
        sheet.style.transformOrigin = 'top center';
      }}
    }}
    fitInvoiceToScreen(true);
    window.addEventListener('resize', function() {{ fitInvoiceToScreen(true); }});
    window.addEventListener('load', function() {{ fitInvoiceToScreen(true); }});
    window.addEventListener('beforeprint', fitPrintToOnePage);
    window.addEventListener('afterprint', function() {{ fitInvoiceToScreen(true); }});
    if (typeof ResizeObserver !== 'undefined') {{
      new ResizeObserver(function() {{ fitInvoiceToScreen(false); }}).observe(document.documentElement);
    }}
    document.querySelectorAll('img').forEach(function(img) {{
      img.addEventListener('load', function() {{ fitInvoiceToScreen(true); }});
    }});
  </script>
  {print_script}
</body>
</html>"""
