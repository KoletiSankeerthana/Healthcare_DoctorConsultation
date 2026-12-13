/**
 * Server-Side Cashfree Gateway Helper (Next.js / Vercel Serverless)
 * Healvia Healthcare Telemedicine Platform
 *
 * Strict runtime resolution and validation for Cashfree PG APIs (v2023-08-01).
 * Never supplies hardcoded credentials and never silently falls back to Sandbox.
 */

function normalizeCashfreeSecret(secret?: string): string {
  const s = (secret || "").trim();
  if (s.startsWith("fsk_")) {
    return "c" + s;
  }
  return s;
}

function isProductionRuntime(): boolean {
  return (
    (process.env.ENVIRONMENT || "").toLowerCase().trim() === "production" ||
    (process.env.VERCEL_ENV || "").toLowerCase().trim() === "production" ||
    (process.env.NODE_ENV || "").toLowerCase().trim() === "production"
  );
}

export interface CashfreeServerConfig {
  environment: "PRODUCTION" | "SANDBOX" | "UNCONFIGURED" | "INVALID";
  isProduction: boolean;
  baseUrl: string;
  appId: string;
  secretKey: string;
  webhookSecret: string;
  apiVersion: string;
  appIdConfigured: boolean;
  appIdType: "none" | "sandbox" | "production";
  secretConfigured: boolean;
  secretType: "none" | "sandbox" | "production" | "custom";
  webhookConfigured: boolean;
  valid: boolean;
  error?: string;
}

export function getCashfreeServerConfig(): CashfreeServerConfig {
  const rawEnv = (process.env.CASHFREE_ENV || process.env.CASHFREE_MODE || "").toUpperCase().trim();
  const appId = (process.env.CASHFREE_APP_ID || "").trim();
  const secretKey = normalizeCashfreeSecret(process.env.CASHFREE_SECRET_KEY);
  const webhookSecret = normalizeCashfreeSecret(process.env.CASHFREE_WEBHOOK_SECRET);
  const apiVersion = (process.env.CASHFREE_API_VERSION || "2023-08-01").trim();
  const prodRuntime = isProductionRuntime();

  let environment: CashfreeServerConfig["environment"];
  let error: string | undefined;

  if (rawEnv === "PRODUCTION" || rawEnv === "PROD") {
    environment = "PRODUCTION";
  } else if (rawEnv === "SANDBOX" || rawEnv === "TEST") {
    environment = "SANDBOX";
  } else if (rawEnv) {
    environment = "INVALID";
    error = `Invalid CASHFREE_ENV value '${rawEnv}'. Expected 'PRODUCTION' or 'SANDBOX'.`;
  } else if (prodRuntime) {
    environment = "PRODUCTION";
  } else if (
    secretKey.startsWith("cfsk_ma_prod_") ||
    (appId && !appId.toUpperCase().startsWith("TEST"))
  ) {
    environment = "PRODUCTION";
  } else if (
    appId.toUpperCase().startsWith("TEST") ||
    secretKey.startsWith("cfsk_ma_test_")
  ) {
    environment = "SANDBOX";
  } else {
    environment = "UNCONFIGURED";
    error = "Cashfree gateway credentials (CASHFREE_APP_ID, CASHFREE_SECRET_KEY) and CASHFREE_ENV are not configured.";
  }

  if (!error) {
    if (environment === "PRODUCTION") {
      if (!appId || !secretKey) {
        error = "Cashfree PRODUCTION mode requires CASHFREE_APP_ID and CASHFREE_SECRET_KEY.";
      } else if (appId.toUpperCase().startsWith("TEST")) {
        error = "Configuration mismatch: Cashfree PRODUCTION mode cannot use a Sandbox/TEST CASHFREE_APP_ID.";
      } else if (secretKey.startsWith("cfsk_ma_test_") || secretKey.startsWith("fsk_ma_test_")) {
        error = "Configuration mismatch: Cashfree PRODUCTION mode cannot use a Sandbox test CASHFREE_SECRET_KEY.";
      }
    } else if (environment === "SANDBOX") {
      if (prodRuntime && rawEnv !== "SANDBOX" && rawEnv !== "TEST") {
        error = "Production deployment requires explicit Cashfree PRODUCTION configuration.";
      } else if (!appId || !secretKey) {
        error = "Cashfree SANDBOX mode requires CASHFREE_APP_ID and CASHFREE_SECRET_KEY.";
      } else if (secretKey.startsWith("cfsk_ma_prod_")) {
        error = "Configuration mismatch: Cashfree SANDBOX mode cannot use a Production CASHFREE_SECRET_KEY.";
      } else if (!appId.toUpperCase().startsWith("TEST")) {
        error = "Configuration mismatch: Cashfree SANDBOX mode cannot use a Production CASHFREE_APP_ID.";
      }
    }
  }

  const isProduction = environment === "PRODUCTION";
  const baseUrl = isProduction
    ? "https://api.cashfree.com/pg"
    : "https://sandbox.cashfree.com/pg";

  const appIdType: CashfreeServerConfig["appIdType"] = !appId
    ? "none"
    : appId.toUpperCase().startsWith("TEST")
    ? "sandbox"
    : "production";

  const secretType: CashfreeServerConfig["secretType"] = !secretKey
    ? "none"
    : secretKey.startsWith("cfsk_ma_prod_")
    ? "production"
    : secretKey.startsWith("cfsk_ma_test_")
    ? "sandbox"
    : "custom";

  return {
    environment,
    isProduction,
    baseUrl,
    appId,
    secretKey,
    webhookSecret,
    apiVersion,
    appIdConfigured: Boolean(appId),
    appIdType,
    secretConfigured: Boolean(secretKey),
    secretType,
    webhookConfigured: Boolean(secretKey || webhookSecret),
    valid: !error && Boolean(appId && secretKey),
    error
  };
}

export function isCashfreeProduction(): boolean {
  return getCashfreeServerConfig().isProduction;
}

export function getCashfreeBaseUrl(): string {
  return getCashfreeServerConfig().baseUrl;
}

export function getCashfreeHeaders(): Record<string, string> {
  const cfg = getCashfreeServerConfig();
  if (!cfg.valid) {
    throw new Error(cfg.error || "Cashfree credentials are not validly configured.");
  }
  return {
    "x-client-id": cfg.appId,
    "x-client-secret": cfg.secretKey,
    "x-api-version": cfg.apiVersion,
    "Content-Type": "application/json"
  };
}

export interface CreateCashfreeOrderParams {
  orderId: string;
  amount: number;
  currency?: string;
  customerId: string;
  customerName: string;
  customerEmail: string;
  customerPhone: string;
  orderNote?: string;
  returnUrl?: string;
  notifyUrl?: string;
  paymentMethod?: string;
}

function resolveCashfreeOrderPaymentMethods(rawMethod?: string): string {
  const clean = (rawMethod || "").trim().toLowerCase().replace(/[-\s]+/g, "_");
  const mapping: Record<string, string> = {
    cc: "cc",
    credit_card: "cc",
    credit: "cc",
    dc: "dc",
    debit_card: "dc",
    debit: "dc",
    card: "cc,dc",
    cards: "cc,dc",
    upi: "upi",
    nb: "nb",
    netbanking: "nb",
    net_banking: "nb"
  };
  return mapping[clean] || "cc,dc,upi,nb,app,paylater";
}

export interface CashfreeOrderResult {
  success: boolean;
  orderId?: string;
  cfOrderId?: string;
  paymentSessionId?: string;
  orderStatus?: string;
  orderAmount?: number;
  error?: string;
  raw?: any;
}

/**
 * Creates an order directly on Cashfree PG API and returns the active payment_session_id.
 */
export async function createCashfreeOrderDirect(
  params: CreateCashfreeOrderParams
): Promise<CashfreeOrderResult> {
  const cfg = getCashfreeServerConfig();
  if (!cfg.valid) {
    return {
      success: false,
      error: cfg.error || "Cashfree gateway credentials are not configured."
    };
  }
  const baseUrl = cfg.baseUrl;
  const headers = getCashfreeHeaders();

  let phone = (params.customerPhone || "9876543210")
    .replace("+", "")
    .replace(/\s+/g, "")
    .replace(/-/g, "")
    .slice(-10);
  if (phone.length < 10) phone = "9876543210";

  const payload: Record<string, any> = {
    order_id: params.orderId,
    order_amount: Math.round(params.amount * 100) / 100,
    order_currency: params.currency || "INR",
    customer_details: {
      customer_id: (params.customerId || "cust_healvia_patient").replace(/[^a-zA-Z0-9_]/g, "_").slice(0, 50),
      customer_name: (params.customerName || "Patient").slice(0, 100),
      customer_email: (params.customerEmail || "patient@healvia.org").slice(0, 100),
      customer_phone: phone
    },
    order_note: (params.orderNote || `Healvia Consultation ${params.orderId}`).slice(0, 200)
  };

  let appUrl = (process.env.NEXT_PUBLIC_APP_URL || "https://healthcare-doctor-consultation.vercel.app").replace(/\/+$/, "");
  if (isCashfreeProduction() && !appUrl.startsWith("https://")) {
    appUrl = "https://healthcare-doctor-consultation.vercel.app";
  }
  let notifyUrl = (process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1").replace(/\/+$/, "") + "/payments/webhook";
  if (isCashfreeProduction() && !notifyUrl.startsWith("https://")) {
    notifyUrl = "https://healthcare-doctorconsultation.onrender.com/api/v1/payments/webhook";
  }

  payload.order_meta = {
    return_url: params.returnUrl || `${appUrl}/payment/success?order_id=${params.orderId}`,
    notify_url: params.notifyUrl || notifyUrl,
    payment_methods: resolveCashfreeOrderPaymentMethods(params.paymentMethod)
  };

  try {
    const res = await fetch(`${baseUrl}/orders`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload)
    });

    const data = await res.json().catch(() => ({}));

    if (res.ok && data.payment_session_id) {
      return {
        success: true,
        orderId: data.order_id || params.orderId,
        cfOrderId: data.cf_order_id || String(data.cf_order_id),
        paymentSessionId: data.payment_session_id,
        orderStatus: data.order_status || "ACTIVE",
        orderAmount: data.order_amount,
        raw: data
      };
    } else {
      const errMsg = data.message || `Cashfree PG responded with status ${res.status}`;
      return {
        success: false,
        error: errMsg,
        raw: data
      };
    }
  } catch (err: any) {
    return {
      success: false,
      error: `Network error connecting to Cashfree PG: ${err.message}`
    };
  }
}

/**
 * Queries real-time order status and payments from Cashfree PG API.
 */
export async function getCashfreeOrderStatusDirect(orderId: string): Promise<{
  isPaid: boolean;
  orderStatus: string;
  cfPaymentId?: string;
  paymentMethod?: string;
  rawOrder?: any;
  rawPayments?: any[];
}> {
  const cfg = getCashfreeServerConfig();
  if (!cfg.valid) {
    return { isPaid: false, orderStatus: "MISCONFIGURED" };
  }
  const baseUrl = cfg.baseUrl;
  const headers = getCashfreeHeaders();

  try {
    const orderRes = await fetch(`${baseUrl}/orders/${orderId}`, {
      method: "GET",
      headers
    });

    if (!orderRes.ok) {
      return { isPaid: false, orderStatus: "UNKNOWN" };
    }

    const orderData = await orderRes.json();
    const orderStatus = (orderData.order_status || "").toUpperCase();

    if (orderStatus === "PAID") {
      let cfPaymentId: string | undefined;
      let paymentMethod: string | undefined;

      try {
        const payRes = await fetch(`${baseUrl}/orders/${orderId}/payments`, {
          method: "GET",
          headers
        });
        if (payRes.ok) {
          const payments = await payRes.json();
          const list = Array.isArray(payments) ? payments : [payments];
          for (const p of list) {
            if ((p.payment_status || "").toUpperCase() === "SUCCESS") {
              cfPaymentId = String(p.cf_payment_id || p.payment_id);
              paymentMethod = p.payment_group || "upi";
              break;
            }
          }
          return {
            isPaid: true,
            orderStatus: "PAID",
            cfPaymentId: cfPaymentId || String(orderData.cf_order_id),
            paymentMethod: paymentMethod || "upi",
            rawOrder: orderData,
            rawPayments: list
          };
        }
      } catch (e) {
        // Fall through
      }

      return {
        isPaid: true,
        orderStatus: "PAID",
        cfPaymentId: String(orderData.cf_order_id),
        paymentMethod: "upi",
        rawOrder: orderData
      };
    }

    return {
      isPaid: false,
      orderStatus,
      rawOrder: orderData
    };
  } catch (err) {
    return { isPaid: false, orderStatus: "ERROR" };
  }
}
