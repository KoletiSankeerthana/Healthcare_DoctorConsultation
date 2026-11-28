import { NextRequest, NextResponse } from "next/server";
import { getAuthenticatedUserAsync, getAuthenticatedUser } from "@/lib/server-auth";

export async function GET(request: NextRequest) {
  try {
    let user = await getAuthenticatedUserAsync(request);
    if (!user) {
      user = getAuthenticatedUser(request);
    }

    if (!user) {
      return NextResponse.json({ authenticated: false, user: null }, { status: 401 });
    }

    return NextResponse.json(
      {
        authenticated: true,
        user
      },
      { status: 200 }
    );
  } catch (err: any) {
    return NextResponse.json({ authenticated: false, error: err.message }, { status: 500 });
  }
}
