/** Entry point: signed-in users go to the dashboard, everyone else to sign-in. */
import { redirect } from "next/navigation";

import { currentUser } from "@/lib/auth";

export default async function Home(): Promise<never> {
  const user = await currentUser();
  redirect(user ? "/dashboard" : "/login");
}
