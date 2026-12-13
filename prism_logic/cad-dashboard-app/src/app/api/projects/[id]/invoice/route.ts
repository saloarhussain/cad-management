import { NextRequest, NextResponse } from 'next/server';
import { createClient } from '@/lib/supabaseServer';
import { invoiceTemplate } from '@/lib/mailer';
import {
  BankAccountInfo,
  extractProjectPaymentPrefs,
  normalizeSellerOrgSettings,
  resolveReceivingAccount,
} from '@/lib/invoiceTemplate';

export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const resolvedParams = await params;
    const projectId = resolvedParams.id;
    const supabase = await createClient();

    // Ensure the user is authenticated
    const {
      data: { user },
    } = await supabase.auth.getUser();
    if (!user) {
      return new NextResponse('Unauthorized', { status: 401 });
    }

    // Fetch the project
    const { data: project } = await supabase
      .from('projects')
      .select('*')
      .eq('id', projectId)
      .maybeSingle();

    if (!project) {
      return new NextResponse('Project not found', { status: 404 });
    }

    // Fetch client (Buyer Details)
    const { data: client } = await supabase
      .from('clients')
      .select('*')
      .or(`name.eq."${project.client}",companyName.eq."${project.client}"`)
      .maybeSingle();

    // Fetch organization settings to populate Seller Details & Receiving Bank Account
    const { data: settings } = await supabase
      .from('settings')
      .select('*')
      .eq('user_id', user.id)
      .maybeSingle();

    const searchParams = request.nextUrl.searchParams;
    const orgSettings = normalizeSellerOrgSettings(settings);

    const customBankName = searchParams.get('bankName');
    const customHolder = searchParams.get('bankHolder');
    const customAccount = searchParams.get('bankAccount');
    const customRouting = searchParams.get('bankRouting');
    const projectPrefs = extractProjectPaymentPrefs(project);
    const paymentMode = searchParams.get('paymentMode') || projectPrefs.paymentMode;
    const requestedBankId = searchParams.get('bankId') || projectPrefs.receivingBankId;

    let bankAccount: BankAccountInfo | null = null;
    if (customBankName || customHolder || customAccount || customRouting) {
      bankAccount = {
        type: 'Bank Account',
        paymentMode: paymentMode || undefined,
        bankName: customBankName || undefined,
        holder: customHolder || undefined,
        value: customAccount || undefined,
        routing: customRouting || undefined,
      };
    } else {
      const resolved = resolveReceivingAccount(settings, requestedBankId);
      bankAccount = resolved
        ? { ...resolved, ...(paymentMode ? { paymentMode } : {}) }
        : paymentMode
        ? { type: paymentMode, paymentMode }
        : null;
    }

    // Generate the HTML
    let html = invoiceTemplate(project, client, orgSettings, bankAccount);

    // If print=true is passed, inject a script to open the print dialog automatically
    const isPrint = searchParams.get('print') === 'true';

    if (isPrint) {
      html = html.replace(
        '</body>',
        '<script>window.onload = function() { window.print(); }</script></body>'
      );
    }

    return new NextResponse(html, {
      headers: {
        'Content-Type': 'text/html',
      },
    });
  } catch (error: any) {
    console.error('[Invoice API Error]:', error.message);
    return new NextResponse('Internal Server Error', { status: 500 });
  }
}
