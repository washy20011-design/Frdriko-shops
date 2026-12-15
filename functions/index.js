import { initializeApp, getApps } from "firebase-admin/app";
import { getAuth } from "firebase-admin/auth";
import { getFirestore } from "firebase-admin/firestore";
import { onRequest } from "firebase-functions/v2/https";
import { WheelError, createWheelService } from "./wheel-service.js";
import { createEngagementService } from "./engagement-service.js";

const REGION = "us-central1";
const app = getApps().length ? getApps()[0] : initializeApp();
const auth = getAuth(app);
const db = getFirestore(app);
const wheelService = createWheelService({ db });
const engagementService = createEngagementService({ db });

function setCorsHeaders(response) {
  response.set("Access-Control-Allow-Origin", "*");
  response.set("Access-Control-Allow-Methods", "POST, OPTIONS");
  response.set("Access-Control-Allow-Headers", "Authorization, Content-Type");
  response.set("Access-Control-Max-Age", "3600");
  response.set("Cache-Control", "no-store");
}

function jsonBody(request) {
  if (request.body && typeof request.body === "object" && !Array.isArray(request.body)) return request.body;
  if (typeof request.body === "string") {
    try {
      const parsed = JSON.parse(request.body);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch (_) {}
  }
  return {};
}

async function authenticatedUid(request) {
  const header = String(request.get("authorization") || "");
  const match = header.match(/^Bearer\s+(.+)$/i);
  if (!match) throw new WheelError(401, "Требуется авторизация.");
  try {
    const decoded = await auth.verifyIdToken(match[1], true);
    if (!decoded.uid) throw new Error("Missing uid");
    return decoded.uid;
  } catch (error) {
    if (error instanceof WheelError) throw error;
    throw new WheelError(401, "Сессия истекла. Войдите в аккаунт ещё раз.");
  }
}

async function sendJson(request, response, action) {
  setCorsHeaders(response);
  if (request.method === "OPTIONS") return response.status(204).send("");
  if (request.method !== "POST") return response.status(405).json({ success: false, error: "Метод не поддерживается." });
  try {
    const uid = await authenticatedUid(request);
    const result = await action({ uid, body: jsonBody(request) });
    return response.status(200).json(result);
  } catch (error) {
    const status = Number.isInteger(error?.status) ? error.status : 500;
    const message = status >= 500
      ? (status === 503 ? "Сервис временно недоступен. Повторите попытку." : "Не удалось обработать запрос. Повторите попытку.")
      : String(error?.message || "Запрос отклонён.");
    if (status >= 500) console.error("Trusted function endpoint failed", error);
    const payload = { success: false, error: message };
    if (Number.isFinite(Number(error?.nextSpinAt))) payload.nextSpinAt = Number(error.nextSpinAt);
    if (Number.isFinite(Number(error?.remaining))) payload.remaining = Number(error.remaining);
    return response.status(status).json(payload);
  }
}

const endpointOptions = {
  region: REGION,
  invoker: "public",
  cors: false,
  maxInstances: 20,
  timeoutSeconds: 60,
};

export const wheelSpin = onRequest(endpointOptions, (request, response) =>
  sendJson(request, response, (context) => wheelService.spin(context)),
);

export const wheelUnlock = onRequest(endpointOptions, (request, response) =>
  sendJson(request, response, (context) => wheelService.unlock(context)),
);

export const referralInitialize = onRequest(endpointOptions, (request, response) =>
  sendJson(request, response, (context) => engagementService.initializeReferral(context)),
);

export const dailyStreakClaim = onRequest(endpointOptions, (request, response) =>
  sendJson(request, response, (context) => engagementService.claimDailyStreak(context)),
);
