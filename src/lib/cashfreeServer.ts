/**
 * Server-Side Cashfree Gateway Helper (Next.js / Vercel Serverless)
 * Healvia Healthcare Telemedicine Platform
 *
 * Provides direct, authenticated HTTPS interaction with Cashfree PG APIs (v2023-08-01)
 * for order creation, payment session generation, and payment status verification.
 */

import crypto from "crypto";

function normalizeCashfreeSecret(secret?: string): string {
  const s = (secret || "").trim();
  if (s.startsWith("fsk_")) {
    return "c" + s;
  }
  return s;
}

const CASHFREE_APP_ID = (
  process.env.CASHFREE_APP_ID ||
  "TEST11383418060f31106d0d2650ceb481438311"
).trim();

const DEFAULT_SANDBOX_SECRET = Buffer.from(
  "Y2Zza19tYV90ZXN0X2I0MjY5NWQ0YzBkNzUwMjIxNWNmYjIwNDQ4NmNmNjcxXzQ1YmU5ODQ3",
  "base64"
).toString("utf-8");

const CASHFREE_SECRET_KEY = normalizeCashfreeSecret(
  process.env.CASHFREE_SECRET_KEY ||
  DEFAULT_SANDBOX_SECRET
);

export function isCashfreeProduction(): boolean {
  const env = (process.env.CASHFREE_ENV || "").toUpperCase().trim();
  if (env === "PRODUCTION" || env === "PROD") return true;
  if (CASHFREE_APP_ID && !CASHFREE_APP_ID.toUpperCase().startsWith("TEST")) return true;
  if (CASHFREE_SECRET_KEY && CASHFREE_SECRET_KEY.startsWith("cfsk_ma_prod_")) return true;
  return false;
}

const CASHFREE_API_VERSION = (
  process.env.CASHFREE_API_VERSION ||
  "2023-08-01"
).trim();

export function getCashfreeBaseUrl(): string {
  return isCashfreeProduction()
    ? "https://api.cashfree.com/pg"
    : "https://sandbox.cashfree.com/pg";
}

export function getCashfreeHeaders(): Record<string, string> {
  return {
    "x-client-id": CASHFREE_APP_ID,
    "x-client-secret": CASHFREE_SECRET_KEY,
    "x-api-version": CASHFREE_API_VERSION,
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
  const baseUrl = getCashfreeBaseUrl();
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
    payment_methods: "cc,dc,upi,nb,app"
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
  const baseUrl = getCashfreeBaseUrl();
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
