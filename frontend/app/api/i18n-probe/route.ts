import { getLocale, getMessages, getTimeZone } from "next-intl/server";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** No message text — only locale/timezone and top-level namespace names. */
export async function GET() {
  const locale = await getLocale();
  const messages = await getMessages();
  const timeZone = await getTimeZone();
  return NextResponse.json({
    ok: true,
    locale,
    timeZone,
    namespaces: Object.keys(messages),
  });
}
