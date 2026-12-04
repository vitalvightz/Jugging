import type { AppLocale } from "./config";

import en from "@/messages/en.json";

export type Messages = typeof en;

export const messages: Record<AppLocale, Messages> = { en };
